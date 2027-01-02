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

**El mapa es la única forma de editar los pasos** (m-25434833). Herwin lo decidió el 2026-12-31: «quiero que
elimines ya definitivamente lista y dejar solo el mapa». Reemplaza la decisión anterior, «el mapa se suma a
la lista». «Más opciones», el enlace de lo que falta, recargar y «atrás» abren el mapa, en el computador y
en el celular. Los 4 pasos guiados no cambian.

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
  arrastrar, «Llevar aquí» al elegir con clic o teclado, «Ya lleva aquí», «Vas por aquí», «Editando ahora»,
  «Nadie llega aquí».
  El paso por donde empieza el menú agrega «· Inicio» («Botones · Inicio»);
  también en la tarjeta simple.
- **Aviso de abajo:** «Revisar» y después «Falta completar».
- **Elegido** es un anillo. El **foco del teclado** se dibuja por fuera del anillo y se suma siempre.
- **«Sin publicar»** es un borde morado continuo y una etiqueta sobre el borde de arriba, con ícono y
  palabra (abajo, «Lo que todavía no ven tus clientes»).
- **Un solo borde a la vez**, el primero de esta lista: «Aquí no cabe» o «No se puede», «Moviendo» (o «Suelta aquí»),
  error («Revisar»; «Falta completar» no lo es), «Editando ahora» o elegido, «Sin publicar», normal. La etiqueta «Sin publicar» se ve en todos, aunque su borde
  ceda. Ni el borde ni la etiqueta cambian el tamaño de la tarjeta.

**Líneas.** Continuas y de 2 px; las del paso elegido, de 3 px y con el color de acento. Mientras se
conecta, la línea es cortada; si no se puede, roja y con el motivo escrito. Un regreso no es una
línea, es la etiqueta «Vuelve a…». La salida de un paso suelto hacia el recorrido tampoco es línea en
Qualify, es la etiqueta «Lleva a…»; la maqueta la dibuja como línea, pero **manda lo de Qualify**.
Las opciones que no se ven salen juntas de «y {n} más». Con más de 15 pasos se dibujan las entradas y las
líneas del paso elegido, y «Ver todas las líneas» muestra
el resto.

**Conectar** (m-25434835; solo en el computador y con `QUALIFY_MENU_MAP=edit`).

- **Cada opción tiene su punto**, también las que vuelven a un paso anterior o terminan ahí. El punto
  mide 10 px, pero se acierta en todo el alto del renglón. «Pasar a una persona» y el formulario no
  tienen. Dos opciones con el mismo identificador tampoco: se arreglan en el panel.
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
- **Para un paso lejos:** «Ir a…» lo busca sin soltar la opción. Fuera de una conexión también
  lista las entradas («Entrada» y «Pasos»); elegir una la trae a la vista y le da el foco. Cada entrada dice a dónde
  lleva («Palabras clave «menu», «pedido» y 1 más → Saludo»): nunca hay dos nombres iguales. Al arrastrar, el mapa se corre
  solo con la mano a menos de 24 px del borde, y a 6 px por cuadro como máximo.
- **La franja, debajo del dibujo,** solo ocupa sitio cuando tiene algo que decir o hay un paso elegido; mide
  54 px, y el dibujo toma ese alto el resto del tiempo. Dice qué hacer, qué cambió y «Deshacer», y el
  lector de pantalla la anuncia. El mensaje dura hasta el siguiente cambio del menú, también si se
  escribe en el editor, o hasta abrir otra versión. Ahí van también «Empezar por este paso»,
  «Cancelar» y «Quitar conexión», que solo sale en «Después» de un texto.
- **El mensaje se lee completo.** Con la franja angosta, «Empezar por este paso» queda solo con su
  ícono mientras hay un mensaje; conserva su nombre accesible. Al usarlo, el foco pasa al paso.
- **El alto es para el dibujo:** a 1280 × 800 mide 520 px o más. Por eso aquí no va el párrafo de
  ayuda, la franja dice en una línea cómo se usa, y Mayús con las flechas queda en la descripción
  accesible. Los botones del mapa son de tamaño 2 (32 px) y no pasan a otra fila: «Ordenar
  automáticamente» va sin borde, y con menos de 680 px de ancho «Alejar» y «Acercar» son íconos,
  «Ordenar automáticamente» dice «Ordenar» y «Ver todas las líneas» dice «Líneas». Conservan su nombre
  accesible.
- **El orden automático no se calcula de nuevo al conectar, agregar o quitar pasos**, ni si un paso
  queda sin llegada. Se calcula al cambiar las opciones o las entradas, al abrir otra vez el mapa, o
  con «Ordenar automáticamente», que por eso aparece después de esos cambios. Al ordenar, el paso
  elegido queda a la vista.
- **Un paso suelto que se conecta no cambia de lugar:** su carril pasa a llamarse «Por acomodar», y los
  que siguen sin llegada lo dicen en su tarjeta.
- **El aviso de arriba del mapa nombra lo que falta para guardar:** «Para guardar, completa «Botones» y 1
  paso más.» Si falta algo en las entradas: «Para guardar, completa lo marcado en rojo en
  «Palabras clave», al inicio del mapa.» Su botón nombra lo primero que dice el aviso y lo abre:
  «Completar «Saludo»» o «Completar palabras clave». Si no hay ningún paso ni entrada marcados, el aviso dice
  el error del menú (por
  ejemplo, dos pasos «Resumen del pedido»).

**Mapa grande y panel** (m-25434833; con `QUALIFY_MENU_MAP` en `view` o en `edit`).

- **En el computador (80em o más) el mapa toma todo el ancho de la página y el alto de la ventana**, sin
  nada debajo. El encabezado de la página se va al desplazarse (con la rueda fuera del dibujo), y al abrir el mapa la tarjeta queda
  arriba. «‹ Paso 1», la salida, está junto al título «El mapa de tu menú», como en el celular, y no en ese
  encabezado: así siempre se ve. Medidas del dibujo sin nada abierto: 380 px de alto o más a 1366 × 640. Al salir del mapa, el
  encabezado vuelve a quedar fijo.
- **El mapa abre en cómo empieza la conversación:** todas las entradas y el primer paso, o al menos su
  nombre, con un zoom de 0,78 a 0,95. Si no caben, «Cuando te escriben» con ese paso; si tampoco, desde
  esa entrada. Por eso las entradas van a 16 px una de otra, igual que en el celular. A 1366 × 640 caben
  cinco con el nombre de «Saludo».
- **Una entrada no muestra «Editar» encima:** se abre con un toque, y el botón taparía la de arriba.
- **Todo se edita en un solo panel**, a la derecha, de 23rem, con «Editar» y «Vista previa». Viene
  cerrado. Lo abren un paso, una entrada y el botón «Vista previa». El mapa se angosta, sin fondo oscuro
  encima, conserva el zoom y deja a la vista lo elegido.
- **Se cierra** con «Cerrar panel», con Escape (si no lo está usando un menú, una lista, un aviso o una
  conexión) o con atrás. El foco vuelve a donde se abrió. Cambiar de vista o cerrarlo no borra lo
  escrito ni la conversación de prueba. «Editar» sin nada elegido abre el paso inicial.
- **Las entradas se editan como un paso:** «Cuando te escriben», «Palabras clave», «Preguntas iniciales»,
  «Comandos» y «Si seguimos sin entender». Cada una abre solo lo suyo. La que no tiene nada sale con
  borde punteado y «Agregar …»; al abrirla dice para qué sirve, con un botón de agregar a todo el ancho y
  sin contador en cero. La que se tocó queda marcada, solo ella, y su renglón se trae a la
  vista, con un borde. Las palabras clave que llevan al mismo paso van juntas: se nombran dos y se cuentan las
  demás, y tocar una abre su renglón («y 1 más», el de la tercera); si cambia a dónde lleva, sigue siendo la misma y el foco vuelve a ella.
- **En el celular** el panel es la misma hoja del paso, a pantalla completa, con «‹ Mapa». Lo que se
  escribió se guarda en el borrador al volver, aunque enseguida se abra otro paso. «‹ …» en el mapa vuelve a
  donde se entró: el paso guiado o la página de menús.
- **Guardar:** en el computador, la barra de guardar y las versiones van arriba del mapa. En el celular el mapa
  las tapa: «Listo, ir a publicar» lleva al paso 4, que las tiene, y lo que se dijo al guardar sale también en
  un aviso corto.
- **Con movimiento reducido** el panel aparece de una vez.

**Lo que todavía no ven tus clientes** (m-25434833; en el computador y en el celular, con
`QUALIFY_MENU_MAP` en `view` o en `edit`). El mapa compara el borrador con la versión publicada, paso por
paso, con `menu_diff` (`qualify_api.whatsapp.menus.diff`).

- **Cuándo sale:** el paso es nuevo o dice algo distinto de lo publicado: nombre, texto, opciones o a
  dónde llevan. Sale al escribir, sin guardar, y sigue después de guardar.
- **Cuándo se va:** al publicar, o si el paso vuelve a quedar como estaba, a mano o con «Deshacer».
- **No cuenta** mover un paso, ni «Ordenar automáticamente». Un menú que nunca se publicó no marca nada.
- **Color:** `--q-map-unpublished`, `-bg` e `-ink` (morado), que ningún estado, familia o línea del mapa
  usa. Contraste, en claro y en oscuro: el borde, 5,05 y 4,33 sobre la tarjeta, 4,55 y 3,65 sobre el
  carril; la palabra, 5,36 y 7,36. Nunca va solo: lleva «Sin publicar» y el ojo tachado, y la palabra está en el
  nombre accesible.
- **Las entradas** llevan la misma etiqueta: la que cambió, no todas. Si se quitó una de varias y ninguna
  otra de su clase lleva a ese paso, no se marca ninguna y lo dice la línea de arriba. Se marcan todas las de una
  clase solo si cambió el orden. Si se quitó lo último de una clase, la lleva su «Agregar …».
- **Durante la revisión de un cambio con IA**, «Nuevo» o «Cambiado» ocupan su lugar: una etiqueta por paso. El paso
  se sigue contando arriba.
- **De lejos** la tarjeta simple conserva la etiqueta con la palabra; una entrada, solo el ícono, porque
  entre dos no hay aire. Los grupos no la llevan: lo dice la línea de arriba.
- **La línea de arriba lo cuenta,** sin otro aviso. Lo que falta para guardar va primero y solo. Si no falta
  nada, estas frases, en este orden:

  | Qué pasa | Qué dice |
  | --- | --- |
  | Pasos nuevos o cambiados | «3 pasos sin publicar.» |
  | Y pasos quitados | «3 pasos sin publicar: 2 en el mapa y 1 que quitaste.» (sin el dibujo, «2 en el menú») |
  | Solo pasos quitados | «Quitaste 1 paso y falta publicar ese cambio.» o «Quitaste 2 pasos y falta publicar esos cambios.» |
  | Además, las entradas | «También cambiaste el inicio del mapa.» |
  | Además, cualquier otra diferencia | «También hay otros cambios.» |
  | Solo las entradas, o solo lo demás | «Tienes cambios sin publicar al inicio del mapa.» o «Tienes cambios sin publicar.» |
  | Qué ven hoy | «Tus clientes siguen viendo la versión 4.» |
  | Ninguna diferencia | «Esto es lo que ven tus clientes.» |
  | Nunca se publicó | «Tus clientes todavía no ven este menú.» |
  | Hay algo sin guardar | Al final, siempre: «Todavía no has guardado.» Se va al guardar, al descartar o cuando el borrador vuelve a ser lo guardado, al deshacer o a mano |

- **Con el menú en pausa** se compara con la versión que vuelve al reanudar. La línea dice primero que está en
  pausa, después los cambios y «Si lo reanudas, vuelve la versión 4, sin estos cambios.»
- **Lo que el editor no muestra** (la pregunta de «Tus productos» antes de las categorías) se conserva al
  editar, al deshacer y al cambiar el menú con IA, y también cuenta como diferencia.
- **Sin el dibujo**, el selector dice «Horario · Sin publicar».

| N.º | Criterio | Prueba |
| --- | --- | --- |
| CA24 | La etiqueta y el borde salen antes de guardar, siguen después y se van al dejar el paso como estaba o al publicar, a 1366 y a 360 px | `test_a_step_says_it_is_not_published`, en `tests/e2e/test_menu_map_unpublished.py` |
| CA25 | Un paso quitado se cuenta en la línea de arriba | la misma |
| CA26 | Lo que falta para guardar va primero en la línea; el borde cede al error y al paso elegido, y la etiqueta no | la misma |
| CA27 | La entrada que cambió lleva la etiqueta; mover un paso no marca nada; de lejos se sigue viendo | `test_a_way_in_and_a_step_moved_by_hand` |
| CA28 | Un menú que nunca se publicó no marca nada | `test_a_menu_never_published_marks_nothing` |
| CA29 | «Todavía no has guardado.» sale al editar y se va al guardar | `test_a_step_says_it_is_not_published`; al deshacer y al descartar, `Qualify/test_menu_map_unpublished.py` |
| CA30 | El puntero encima no le quita el borde a una entrada sin publicar | `test_a_way_in_and_a_step_moved_by_hand` |
| CA31 | De varias entradas se marca solo la que cambió | `test_one_of_several_ways_in`, en `Qualify/test_menu_map_unpublished.py` |

**En la mano y en el editor** (m-25463212). Tres estados que antes solo decía la línea del tipo:

| Estado | Borde | Además |
| --- | --- | --- |
| Moviendo, con el ratón o con el teclado | Cortado, 2 px, `--q-map-edge-on` | Ícono y «Moviendo» |
| Aquí no cabe: encima o muy cerca de otro paso o de una entrada | Cortado, 3 px, `--q-map-refused` | Ícono y «Aquí no cabe» en rojo, antes de soltar. Al volver a un sitio libre se va |
| Editando | Continuo, 1 px, `--q-map-edge-on`; con un error, el normal | Encabezado relleno (`teal-4`), lápiz y «Editando ahora», también en un paso al que nadie llega |

- **En la mano, el borde cortado reemplaza al anillo de elegido y al encabezado relleno.** El foco del teclado se
  sigue viendo por fuera, continuo. La etiqueta «Sin publicar» se queda.
- **Si la tarjeta muestra todas sus opciones,** el borde cortado las rodea también. De lejos no se leen: el paso
  elegido no las despliega, y el anillo, el borde, los puntos y las líneas quedan en la tarjeta que se ve.
- **El paso que se está editando no muestra «Editar» encima,** ni con el ratón ni con el teclado: ya dice «Editando
  ahora». El botón vuelve al cerrar el editor o pasar a «Vista previa»; los demás pasos lo conservan.
- **«Nadie llega aquí» y «Editando ahora» no caben juntas** en la línea del tipo. Mientras se edita, la tarjeta dice
  «Editando ahora» y el motivo completo se lee debajo del mapa. Al cerrar el editor vuelve el aviso.
- **De lejos** el borde mide en pantalla lo mismo, y la tarjeta simple dice «Moviendo» o «Aquí no cabe» del mismo
  color. Al soltar donde no cabe, el paso vuelve con su borde de antes y el motivo se lee debajo del mapa.
- **`--q-map-refused`** es `tomato-11` en claro y `tomato-10` en oscuro: rojo en los dos, y no el café o el rosado de
  `--q-map-error-ink`. Contraste medido, el menor de los dos temas: bordes 4,0 a 1 sobre el carril; textos 4,8 a 1.
- **En el celular** los pasos no se mueven a mano y el editor tapa el mapa: ahí no se ve ninguno de los tres.

| N.º | Criterio | Prueba |
| --- | --- | --- |
| CA34 | Al mover un paso, borde cortado de acento y «Moviendo»; donde no cabe, rojo y «Aquí no cabe» antes de soltar; de vuelta a un sitio libre, el rojo se va | `test_a_step_in_the_hand`, en `tests/e2e/test_menu_map_states.py` |
| CA35 | Al soltarlo donde no cabe vuelve a su lugar sin borde rojo, y el motivo se lee debajo del mapa | la misma |
| CA36 | Con el teclado, lo mismo; el foco se ve además del borde, en claro y en oscuro | `test_moved_with_the_keyboard_in_both_themes` |
| CA37 | El paso que se edita tiene el encabezado relleno, el lápiz y «Editando ahora» | `test_the_step_being_edited` |
| CA38 | De lejos también se distinguen, y sobre una entrada tampoco cabe | `test_in_the_hand_from_far` |
| CA39 | Ningún estado cambia el tamaño de la tarjeta; bordes de 3 a 1 o más y textos de 4,5 a 1 o más | todas las de ese archivo |
| CA40 | Un paso al que nadie llega dice «Editando ahora» mientras se edita, y el motivo sigue debajo del mapa | `test_editing_a_step_nobody_leads_to` |
| CA41 | De lejos, cada tarjeta ocupa todo su lugar y contiene sus puntos, también la elegida con más de 4 opciones | `test_the_chosen_step_with_many_options_from_far` |

**El paso elegido sigue a la vista** (m-25434833):

- **En el celular**, al tocar un paso cortado el mapa sube o baja solo lo necesario para verlo entero, con su
  «Editar»: los vecinos siguen ahí. Al volver del editor, el mapa está donde
  la persona lo dejó; solo se mueve si el paso quedó fuera de la vista.
- **Si el marco se acorta** (la línea de arriba ocupa un renglón más, aparecen las barras del navegador), el paso
  que se veía entero sigue entero. Si la persona lo dejó cortado o fuera, o está moviendo el mapa, no se toca.
- **Con Tab**, el mapa trae el paso al marco y la página no se mueve.

| N.º | Criterio | Prueba |
| --- | --- | --- |
| CA32 | El paso elegido sigue entero cuando el marco se acorta; donde lo dejó el dedo, se queda | `test_the_chosen_step_stays_whole_when_the_map_shrinks`, en `tests/e2e/test_menu_map_phone.py` |
| CA33 | Tab hacia un paso fuera de la vista mueve el mapa, no la página | `test_tab_brings_the_map_and_not_the_page`, en `tests/e2e/test_menu_map_gestures.py` |

**Cómo se mueve el mapa** (m-25434833). En el computador, el dibujo se mueve libre a lo ancho y a lo alto,
como una hoja. En el celular no cambió nada.

| Gesto | Mac | Windows y Linux | Celular |
| --- | --- | --- | --- |
| Dos dedos en el panel táctil, Magic Mouse o rueda | Mueve el mapa a lo ancho y a lo alto, lo mismo que los dedos | Igual; la rueda clásica, arriba y abajo | No aplica |
| Mayús y rueda | A los lados | A los lados | No aplica |
| Dos dedos o rueda, arriba o abajo, con el mapa cortado de ese lado | Primero la página, hasta que se ve el mapa completo, con sus botones; después el mapa | Igual | No aplica |
| Pellizcar | Acerca o aleja donde está el puntero; nunca la página. También en Safari | Igual | Acerca o aleja |
| Cmd y rueda, o Ctrl y rueda | Acerca o aleja donde está el puntero | Ctrl y rueda | No aplica |
| Arrastrar el fondo, o con el botón del medio | Mueve el mapa | Igual | Un dedo mueve el mapa, también sobre un paso |
| Arrastrar un paso | Lo acomoda | Igual | No acomoda pasos |
| Espacio y arrastrar | Mueve el mapa desde cualquier parte, también sobre un paso, con una mano de puntero | Igual | No aplica |
| Deslizar a los lados hasta el borde | Nunca vuelve a la página anterior | Igual | No aplica |
| Rueda fuera del dibujo: barras, franja, panel, menú de la aplicación | Mueve la página o ese panel | Igual | No aplica |

- **El dibujo** es todo lo que está dentro del borde: también «Editar», los nombres de los carriles y la línea
  de «React Flow». Ahí la rueda es del mapa, salvo en la regla que sigue. Al encabezado de la página se
  llega con la rueda sobre las barras; si al correrse la página el dibujo queda bajo el puntero, ese gesto
  sigue siendo de la página.
- **Al volver del encabezado, la página no se queda a medias:** cuenta el mapa completo, con los botones y la ayuda
  de abajo, y lo que se ve de verdad: el borde de la parte de la página que se desliza, no el de la ventana. Si
  queda cortado por abajo y la rueda baja, o por arriba y la rueda sube, se mueve la página mientras pueda. Con
  ese lado entero a la vista, o sin más página, se mueve el mapa: en una ventana muy baja tampoco se queda quieto. Con
  Mayús, a los lados, al pellizcar, con Cmd o Ctrl, o con un paso o una línea en la mano, siempre es del mapa.
- **El mapa tiene un límite:** el centro del marco no sale del menú dibujado, con la rueda, con Espacio y
  arrastrar, ni al arrastrar el fondo. Si ya estaba afuera (un menú pequeño, al abrir, o después de alejar), no
  salta: solo deja volver. «Ver todo el menú», «Ir a…» y los movimientos que hace el mapa solo no tienen ese
  límite. En una esquina del dibujo sin pasos todavía puede verse solo un carril vacío; ahí sale el aviso de abajo. Se usa uno propio porque `translateExtent`, el de React Flow, devolvería el mapa de un salto.
- **Ayuda corta:** junto a «Ver todo el menú» dice «Mueve el mapa con la rueda o con dos dedos.» hasta la
  primera vez que la persona mueve el mapa (con la rueda, al arrastrar el fondo o con Espacio); después, la ayuda de siempre. Vuelve al cargar la página otra vez: no
  se guarda nada. No aparece mientras se conecta o se mueve un paso, ni en lugar de un aviso o de las notas de un paso.
- **Si el menú queda fuera de la vista** (solo en la computadora): cuando el mapa se detiene, lo haya movido lo
  que lo haya movido, y ningún paso ni entrada toca el marco, esa ayuda dice «Tu menú quedó fuera de la vista. Toca
  «Ver todo el menú».». Se quita cuando el mapa se detiene con alguno a la vista. También se
  revisa al cambiar el tamaño del marco (se abre el panel o cambia la ventana). No cambia a mitad de un movimiento. Va antes que la ayuda de la rueda, la de los grupos y las notas de un paso, pero no reemplaza un aviso
  ni la ayuda de conectar o mover un paso.
- **En Windows y Linux cambió:** la rueda clásica movía la página y ahora mueve el mapa. Es una sola regla
  para todos los sistemas, porque el navegador no dice si el gesto viene de una rueda o de un panel táctil,
  y adivinarlo falla.
- **Espacio con el teclado hace lo mismo de antes** («elige y entra a sus opciones», presionar un botón). Con
  el puntero sobre el dibujo lo hace al soltar la tecla, y no lo hace si en medio se presionó el ratón. Ahí
  Espacio tampoco baja la página, aunque el foco no esté en el mapa. En un
  campo de texto, una lista o un menú, Espacio es siempre de ellos.
- **Una caja que se desplaza dentro de un paso** (hoy no hay ninguna: ni tablas ni registros) lleva las clases
  `nowheel nodrag nopan`, solo mientras tenga más que mostrar; si no, la rueda no haría nada ahí. Con ellas la
  rueda mueve la caja, al llegar al final no mueve el mapa ni la página (`overscroll-behavior: contain`, que
  ya pone la hoja de estilos), arrastrar dentro no mueve el paso, y pellizcar no agranda la página.
  `test_every_box_that_scrolls_in_the_map_is_known` falla si aparece una caja nueva sin decidirlo.

Criterios de aceptación; las pruebas están en `tests/e2e/test_menu_map_gestures.py`, salvo otra indicación:

| N.º | Criterio | Prueba |
| --- | --- | --- |
| CA1 | La rueda mueve el mapa en los dos sentidos, uno a uno, sobre el fondo, un paso y una entrada | `test_the_wheel_and_the_pinch` |
| CA2 | Con Mayús, a los lados, aunque el sistema ya haya girado la rueda | la misma, también como Mac |
| CA3 | Pellizcar acerca donde está el puntero y no agranda la página | la misma; con los dedos, a mano |
| CA4 | Cmd o Ctrl y rueda acercan donde está el puntero; al soltar la tecla, la rueda vuelve a mover | la misma |
| CA5 | «Editar», los nombres de los carriles y el pie del dibujo responden igual que el fondo | la misma |
| CA6 | Deslizar más allá del borde no mueve la página ni vuelve atrás | la misma (el navegador recibe la orden); el gesto real, a mano |
| CA7 | Sobre las barras, la rueda mueve la página y no el mapa | la misma y `test_menu_map.py` |
| CA8 | Espacio y arrastrar mueve el mapa desde el fondo, un paso, un punto o «Editar», sin elegir, mover ni conectar | `test_space_is_a_hand` |
| CA9 | Espacio con el teclado hace lo de antes, con el puntero dentro o fuera del dibujo | la misma y `test_menu_map_connect.py` |
| CA10 | Después de tocar «Acercar», Espacio y arrastrar no acerca; Espacio solo, sí, una vez | `test_space_is_a_hand` |
| CA11 | La mano no se queda pegada al cambiar de ventana o con Cmd | la misma; Cmd+Tab real, a mano |
| CA12 | Un campo de texto conserva sus espacios | la misma |
| CA13 | Con la rueda mientras se arrastra un paso o una línea, terminan donde está el puntero | `test_the_wheel_while_something_is_held` |
| CA14 | Una caja que se desplaza dentro de un paso cumple su regla | `test_a_box_that_scrolls_inside_a_step` |
| CA15 | Con 60 pasos, mover el mapa no cambia ninguna tarjeta | `test_sixty_steps_are_not_drawn_again`; que se sienta fluido, a mano |
| CA16 | El botón izquierdo y el del medio mueven el mapa desde el fondo; arrastrar un paso lo acomoda | `test_the_wheel_while_something_is_held` y `test_menu_map_move.py` |
| CA17 | El celular queda igual | `test_menu_map_phone.py` |
| CA18 | Con la rueda, con Espacio o al arrastrar el fondo, el centro del marco no sale del menú dibujado; siempre se puede volver y nunca salta | `test_the_map_has_a_limit` |
| CA19 | Con el mapa cortado, la rueda primero lo trae entero, con «Ver todo el menú» y la ayuda, y después mueve el mapa; también en una ventana muy baja | `test_back_from_the_header_of_the_page` |
| CA20 | En Safari, pellizcar acerca donde está el puntero, una sola vez, y no agranda la página | `test_the_pinch_of_safari`, **con eventos simulados**; en un Safari real, a mano |
| CA21 | A 1366 × 640 y a 1440 × 900, «Volver al paso 1» se ve junto al título del mapa, una sola vez | `test_the_way_back_and_how_to_move` |
| CA22 | La ayuda de la rueda se ve hasta mover el mapa por primera vez, con la rueda, el fondo o Espacio, y no mientras se conecta un paso | la misma y `test_how_to_move_is_told_until_it_moves` |
| CA23 | En la computadora, si el mapa se detiene sin ningún paso ni entrada a la vista, la ayuda lo dice y nombra «Ver todo el menú»; al tocarlo, se quita. No sale a mitad de un arrastre, ni vuelve a dibujar las tarjetas | `test_the_menu_out_of_view` y `test_sixty_steps_are_not_drawn_again` |

Lista a mano, **todavía sin hacer en equipos reales**:

- [ ] Magic Mouse en Mac: deslizar en diagonal, y a los lados más allá del borde sin volver atrás.
- [ ] Panel táctil de MacBook: deslizar en diagonal y pellizcar.
- [ ] Rueda clásica en Windows: sola, con Mayús y con Ctrl.
- [ ] Todo lo anterior en Chrome, Firefox y Safari. En Safari, pellizcar llega de otra forma y solo se probó con eventos simulados: míralo primero.
- [ ] Espacio y arrastrar, y Cmd+Tab con Espacio presionado.
- [ ] Un menú de 60 pasos: el mapa no salta.
- [ ] Ir al encabezado de la página y volver, con el panel táctil y con el puntero abajo: se ve el mapa completo, con sus botones.

**Al abrir** se ve cómo empieza la conversación: «Cuando te escriben» y, si caben con letra legible, también
el paso inicial, o al menos su nombre. Si no caben, manda la entrada. Salir del mapa pone el foco en el título del paso guiado.

**En el celular, un aviso a la vez,** encima de los botones de abajo, con «Deshacer» y la X de 44 px.

**Sin el dibujo** (m-25434833; con `QUALIFY_MENU_MAP=off`, o si el mapa no carga). No es la lista de antes:
un mensaje, «Intentar de nuevo» (no sale con `off`) y el selector «Qué quieres cambiar», con las entradas y
los pasos. Cada uno abre el mismo panel, o la misma hoja en el celular. También se agrega, se quita, se
deshace, se prueba, se guarda y se publica. El panel sube a la vista y su título toma el foco.

**Agregar y quitar pasos** (m-25434836). Se puede en el computador y en el celular, en `view` y en `edit`.
En `view`, «Lleva a» conecta los pasos; hacerlo sobre el dibujo pide `edit` y un computador.

- **«Agregar paso»**, junto a «Deshacer», ofrece los 8 tipos y deja el paso suelto. **«Agregar un paso
  aquí»** (solo en `edit`) sale en la franja al tocar el punto de una opción, y conecta esa opción con el paso
  nuevo.
- **En medio de una conexión**, la primera salida del paso nuevo sigue al destino que había; las demás
  quedan por elegir. Si el paso nuevo termina la conversación, la franja lo avisa antes y pregunta
  «Agregar» o «No agregar».
- **El paso nuevo** queda elegido, a la vista, con el foco en su texto y sin reclamar nada. Lo que le falta sale en
  cada campo al dejarlo, y todo al cerrar el paso, abrir otro o ir a publicar («Falta completar»); mientras
  tanto tampoco se puede guardar ni publicar. Se
  dibuja cerca de donde se agregó, sin tapar a otros y sin mover ninguno.
- **«Quitar este paso»** está en la franja; en el celular y sin el dibujo, al final del paso abierto. Suprimir
  o Retroceso hacen lo mismo solo con el foco en el
  paso, nunca en una opción ni al escribir. El último paso no se quita.
- **Si el paso estuvo en alguna versión publicada**, primero se avisa que los botones de mensajes viejos
  dejan de funcionar. Si no se puede saber, también se avisa. El foco empieza en «No quitar».
- **El mensaje dice qué quedó sin destino,** con los nombres de las entradas: cuántas opciones, el paso
  inicial, las palabras clave, las preguntas iniciales y los comandos. Con más de 3 nombres dice cuántos
  hay de cada uno. El foco pasa a un paso cercano y el mapa queda a la vista.
- **Un «sí» vale una vez** y solo para la pregunta que está en la franja: si el menú cambió o se abrió
  otra versión, no hace nada. El segundo clic de un doble clic en la franja tampoco.
- **Cada acción es un solo «Deshacer»**, con sus conexiones; el paso quitado vuelve a su lugar.
- **Con menos de 680 px de ancho**, «Empezar por este paso» es siempre un ícono; con un mensaje y menos
  de 900 px, también «Quitar este paso». Conservan su nombre accesible.

**Cambios con IA** (m-25434965; en el computador y en el celular, con `QUALIFY_MENU_MAP=edit` y
`QUALIFY_MENU_MAP_AI=on`, que viene apagado). El servidor lee los dos otra vez en cada pedido.

- **«¿Qué quieres cambiar?»** va arriba de «Editar», en el panel, y «Pedir un cambio» lo abre sin
  ningún paso abierto; en el celular, debajo del mapa.
  Nada se envía sin «Hacer el cambio», y un doble clic pide una sola vez.
- **Mientras trabaja** se puede leer y mover el mapa, y hay «Cancelar». Si en ese tiempo cambió el
  borrador, el menú, la versión o el número, no se aplica nada y se dice. **Salir del mapa** («‹ Volver…»,
  «Listo, ir a publicar» o atrás) descarta el pedido o la pregunta, y al volver se dice. Abrir
  un paso no es salir: en el celular su hoja va sobre el mapa y el pedido sigue.
- **Con el panel cerrado o en «Vista previa»**, el pedido sigue: «Pedir un cambio» dice «Haciendo el
  cambio…», la franja del mapa cuenta el resultado o el error, y una pregunta abre el panel.
- **Lo que escribió el dueño no se pierde:** el campo se vacía solo cuando el cambio ya está en el
  borrador, y al deshacer vuelve.
- **El resultado queda sin guardar**, como un solo «Deshacer» que devuelve el borrador exacto. El
  «Deshacer» de la tarjeta sale mientras ese cambio sea el último; el de arriba del mapa sirve igual.
- **El mensaje dice siempre que no está guardado** y qué sigue: tocar «Listo, ir a publicar», completar lo
  que está entre `[ ]`, o completar lo que falta para poder guardar. Si publicar está detenido por algo que
  la respuesta no nombra (formulario de pedido, nombres repetidos, otra versión más nueva), dice «Revisa lo que
  falta antes de publicar.» Sale de lo mismo que miran los botones: `error_count`, `_gap_places` y
  `publish_held`, que también usa `can_publish`. «Listo, ir a publicar» está arriba del mapa en el
  computador y al final del mapa en el celular, que se corre para que el mensaje y el botón se vean.
- **La respuesta empieza por «Te falta completar:»**, con un renglón por paso para los `[…]`, uno por opción
  sin destino con las palabras del mapa («Falta elegir a dónde lleva») y «Nadie llega aquí». El último
  nombra lo demás del menú que no deja guardar o publicar, aunque no sea del cambio: «En tu menú también
  falta completar: «Saludo» y «Horario»» (sin «también» si es el único; hasta tres pasos por nombre). Un
  error que no es de un paso se dice como en `save_line`. Debajo, un
  renglón por tipo de cambio: Cambiado, Nuevo, Quitado e Inicio. Se calcula otra vez con cada cambio del
  borrador (`vm.done`): lo que el dueño arregla sale, y si lo deshace vuelve.
- **Una sola voz.** El lector de pantalla oye la respuesta completa una vez (`ask_spoken`);
  después, solo cuánto queda («Quedan 3 cosas por completar.»); «Ya no falta nada por completar.» solo si
  ya se puede publicar. Si el cambio se hizo en el mapa, lo dice la
  franja junto con su mensaje. Con una respuesta en pantalla, la línea fija y los avisos de la vista
  previa no se anuncian; donde la tarjeta no está, sí (`ask_heard`).
- **El panel tiene un solo desplazamiento** y su final se desvanece mientras haya más. Al abrir
  un paso, su título queda arriba y su texto a la vista. No le pongas alto propio al paso.
- **En el celular**, «Cancelar» y las preguntas se corren hasta quedar a la vista, y «Deshacer» está arriba,
  junto a «Agregar paso».
- **Lo que no se pudo hacer** lleva el ícono de aviso. Cancelar, no quitar y deshacer no llevan ícono.
- **La marca en el mapa** es una etiqueta con ícono y palabra, «Nuevo» o «Cambiado», antes del tipo del
  paso; también en la tarjeta simple y en el nombre accesible. Con otro aviso en ese renglón se ven los
  dos, menos con «Editando ahora», que no cabe al lado: ahí la marca queda solo en el nombre accesible. Se
  quita al guardar, al deshacer o al abrir otra versión.
- **Si quita un paso que estuvo publicado**, pregunta antes de aplicar cualquier cosa, con «No quitar» y
  «Quitar». Si el pedido trae otros cambios, dice que sin quitar el paso no se hace ninguno. Un «sí» vale
  una vez y solo para esa pregunta y ese borrador, que guarda el servidor.
- **Si no se puede,** no cambia nada y dice el motivo. Las palabras de cada código están en
  `whatsapp_menu_ask_vm.py` y en `REFUSED`.
- **Un paso nuevo** se dibuja junto al que lleva a él; con varios, o si cambian las opciones de un paso,
  el orden automático se calcula de nuevo. Lo que el dueño movió a mano no se mueve.
- **Procedencia:** la versión guarda el modelo y la versión de las instrucciones (`save_version(ai=…)`)
  del último cambio con IA que siga en el borrador. Al deshacer vuelve la que había; sin ninguna, no se
  guarda nada. Una versión que ya la tenía la conserva al abrirla y guardar otra. Reescribir a mano todo lo
  que escribió la IA no la quita: aceptado.
- **Registro:** `log_map_ai_edit(tenant_id, actions=…, undone=…)`, al aplicar y al deshacer. No lleva el
  pedido ni los textos.

**Conversación de prueba** (m-25434837; con `QUALIFY_MENU_MAP` en `view` o en `edit`). El mapa muestra en
qué paso va la vista previa. Solo lee: no elige el paso, no envía nada y no muestra chats reales.

- **«Vas por aquí»** es una etiqueta con ícono y palabra en la línea del tipo, en negro sobre claro (al
  revés en oscuro). No es el anillo: un paso puede estar elegido, señalado, las dos cosas o ninguna.
- **Cuál se ve si no caben todas:** primero lo que pasa al arrastrar o conectar, después «Vas por aquí» y
  después las demás («Editando ahora», «Nadie llega aquí», «Nuevo», «Cambiado», «· Inicio»). A su lado
  solo cabe el tipo. La que no se ve queda en el nombre accesible.
- **El paso lo dice el motor** (`step_with_place`, en `qualify_api.whatsapp.menus.engine`), nunca el texto
  del mensaje. En un final es el paso final; con un formulario, el paso del formulario: la vista previa no
  inventa el envío.
- **Mientras se pregunta el pago** se marca, dentro de la tarjeta, la nota «Antes de pasarte el chat, le
  preguntamos cómo quiere pagar.», con contorno e ícono, además de la etiqueta del paso. Si la tarjeta no
  tiene esa nota (el mapa no
  cambia de alto lo que ya dibujó, o el pago se vuelve a preguntar desde un paso fuera del camino de
  «Confirmar»), la nota ocupa el lugar del texto mientras se pregunta. Ninguna tarjeta cambia de alto.
- **De lejos**, la tarjeta simple lleva la etiqueta arriba del nombre y el grupo dice «Vas por aquí · 3 pasos».
  El nombre ocupa dos líneas como máximo, o una si no caben, y termina en «…»; completo queda en el
  nombre accesible.
- **La vista se mueve** con cada respuesta solo si el paso no está a la vista. No quita el foco del campo
  del chat. Con movimiento reducido llega de una vez. Deshacer un cambio no la mueve.
- **El chat baja a la última respuesta** en cada turno, también sin el mapa. Se mueve solo su caja, nunca
  la página ni el foco.
- **Junto al mapa**, la vista previa es una de las dos vistas del panel. El chat toma el alto que queda,
  para que su campo y el mapa se vean a la vez.
- **Si el menú cambia** (a mano, con la IA, al deshacer), la señal se quita y queda «Cambiaste el menú.
  Reinicia para probar los cambios.» Si se deshace hasta el menú que se estaba probando, vuelve sin
  anunciarse. «Reiniciar» y cambiar de menú, versión, marca o negocio también la quitan.
- **Una sola voz:** junto al mapa, cada respuesta se anuncia una vez («Vas por aquí: «Horario».») en la
  línea de la vista previa, que también dice la pausa. La tarjeta de la IA no la repite ni la calla.
- **En el celular**, el botón «Vista previa» del mapa abre la conversación sobre él, con «‹ Mapa» para
  volver. En el paso 4, «Ver en el mapa» está debajo del chat, solo si hay un paso que señalar. Abre el mapa
  en ese paso, con el foco en su tarjeta. «‹ Vista previa» vuelve a la conversación como estaba.
  Las opciones del chat, el campo y «Enviar» miden al menos 44 px, también sin el mapa.

## 5. Qué toma cada historia

| Historia | Qué usar | Cuidado con |
| --- | --- | --- |
| m-25434829 · Ver en el computador | Tarjeta, carriles, líneas, estados de elegido, foco y aviso, tarjeta simple y grupos al alejar (`grupos.jsx`), `--q-map-*` | Alto y carril por paso en `menu_map_layout.py`. La rueda mueve el mapa («Cómo se mueve el mapa») |
| m-25434838 · Guardar posiciones | Estados «Moviendo» y «Aquí no cabe», «Ordenar automáticamente» solo si algo se movió | Regla 12. La línea de un paso movido puede pasar por debajo de otra tarjeta |
| m-25434831 · Celular, teclado y lector | Lista en el orden de la conversación, con el carril de cada paso, hoja «Editar», foco por fuera del anillo, «Lleva a» con búsqueda (`elegir.jsx`) | La maqueta mueve el mapa con dos dedos; el ticket pide el mapa a pantalla completa con un dedo y de arriba abajo: **manda el ticket**. De arriba abajo va en una columna, sin carriles |
| m-25434832 · Formulario y pago | Aviso y final del paso | Las notas del pago dentro del paso no están diseñadas; usa el renglón de final y no agregues pasos |
| m-25434835 · Conectar | Punto de salida por opción, línea cortada, «Suelta aquí», motivo cuando no se puede, mensaje con «Deshacer» | Los textos finales son los del ticket. La acción es `qualify_api.whatsapp.menus.edit`: la pantalla solo la llama |
| m-25434836 · Agregar y quitar | Paso nuevo que dice lo que le falta al dejarlo; pasos sueltos abajo; aviso antes de cortar una conexión o de quitar un paso publicado | Las acciones son `AddStep` y `RemoveStep` de `qualify_api.whatsapp.menus.edit` |
| m-25434833 · Encender para todos | Esta guía, para revisar claro, oscuro y 360 px | Los pendientes de la sección 7 |
| m-25463212 · Tres estados de la tarjeta | El orden de los bordes de la sección 2 | «Sin publicar» es continuo y cede a los tres; su etiqueta se queda |
| m-25434965 · Cambios con la IA | La etiqueta «Nuevo» o «Cambiado» y la lista de la sección 2 | La etiqueta va con palabra e ícono, nunca solo con color |
| m-25434837 · Conversación de prueba | «Conversación de prueba», en la sección 2 | «Vas por aquí» no es el anillo de elegido: son independientes |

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
| Celular | El mapa va en una columna, sin franja ni instrucciones de teclado (m-25434831). Falta: la columna es larga con 60 pasos; «Ir a…» lleva a uno | Sin ticket |
| Lector de pantalla | El mensaje dentro de la hoja «Editar» aparece ya escrito, y algunos lectores no lo anuncian | m-25434831 |
| Lector de pantalla | El formulario se anuncia como «Aquí termina» y un paso suelto, con el carril de su tipo | m-25434831 |
| Entradas | Al alejar el mapa pierden su texto y queda el ícono | m-25434829 |
| Enlace «Saltar el mapa» | Al recibir el foco empuja el contenido 52 px | m-25434831 |
| Contraste | En claro, con el mapa muy alejado, algunas líneas quedan un poco por debajo de 3:1 (2.84) | m-25434829 |
| Grupos | En el computador, los de carriles bajos miden 28 px de alto. Con toque miden 44 | m-25434829 |
| Franja de conectar | Resuelto: con 1280 × 800 el dibujo mide 542 px con la franja (medía 206) | m-25434833 |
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

## 8. Encender el mapa

El mapa está encendido para todos los negocios, en modo `view`, sin definir ninguna variable
(m-25434833). Dos variables, que el servidor lee en cada pedido, sirven para apagarlo de emergencia o
limitarlo:

| Variable | Valores | Si falta o está vacía |
| --- | --- | --- |
| `QUALIFY_MENU_MAP` | `off`, `view` (el mapa con todo lo necesario para editar el menú: abrir, agregar, conectar con «Lleva a» y quitar pasos) o `edit` (en el computador, además conectar y agregar sobre el dibujo). Cualquier otro valor cuenta como `off`: sin el dibujo, con el selector de la sección 2 | `view` |
| `QUALIFY_MENU_MAP_TENANTS` | `all`, o UUID de negocios separados por comas. Una sola entrada inválida, o solo comas, apaga todas; la entrada inválida deja un aviso en el registro sin el valor | Todos los negocios |

Un negocio ve el mapa solo si el modo es `view` o `edit` **y** está en la lista. Los demás editan con
el selector de «Sin el dibujo». «Pídele un cambio a la IA» pide además `edit` y
`QUALIFY_MENU_MAP_AI=on`.

En producción no hace falta definirlas. Si hay que cambiarlas, se usa `just env-push`, sin construir una
imagen nueva (README, «Cambiar un secreto»): copia del `.env` local solo las claves nombradas y recrea los
servicios que las leen: la app se corta cerca de un minuto para todos los negocios y, si un servicio está
terminando un trabajo, el cambio puede tardar unos 5 minutos más (`docs/despliegue-hetzner.md` §7.5). Mejor
hacerlo sin trabajos en curso. Primero con `--dry-run`. Una clave que producción todavía no tiene necesita
el sí del fundador (`qualify-prod-ops`). El código que las lee ya tiene que estar desplegado.

```bash
just env-push qualify-prod --dry-run QUALIFY_MENU_MAP QUALIFY_MENU_MAP_TENANTS
just env-push qualify-prod QUALIFY_MENU_MAP QUALIFY_MENU_MAP_TENANTS
```

- **Ojo:** si producción ya tiene `QUALIFY_MENU_MAP=off`, ese valor gana y el mapa sigue apagado hasta
  cambiarlo. Lo mismo pasa con una lista en `QUALIFY_MENU_MAP_TENANTS`: solo esos negocios lo ven.
- **Limitarlo a unos negocios:** poner sus UUID en `QUALIFY_MENU_MAP_TENANTS`. No los escribas en el
  repositorio. Para volver a todos: `all`.
- **Apagarlo:** poner `QUALIFY_MENU_MAP=off` en el `.env` local y hacer `env-push` de esa clave. Los
  negocios siguen editando, guardando y publicando, con el selector. El mapa sigue a la vista hasta que la app
  se reinicia. `env-push` no acepta un valor vacío.
- **Apagarlo sin variables:** revertir el PR que lo encendió para todos. Cuando ese cambio se despliegue
  (solo, si `QUALIFY_AUTO_DEPLOY` lo permite), y sin variables, el mapa vuelve a quedar apagado.

Al apagarlo no se pierde ningún menú: el mapa y el selector editan el mismo borrador y las mismas
versiones, y el lugar de cada paso queda guardado para cuando se vuelva a encender.
