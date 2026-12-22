# Evaluación — la capa que elige una receta del estilo (m-25042550)

Compara, sobre las mismas piezas, `write_style_texts` (`capa-estilo-v2`: una receta del estilo activo
y solo sus huecos, con la revisión `revision-estilo-v3`) con la capa genérica de producción
(`write_layers`, hoy `capa-v5`). **Gasta dinero real** (Claude Sonnet 5.5 y Haiku 5.5). Solo ha
corrido la revisión de textos en dev (abajo, «Corridas pagadas»); test no se ha visto.

La regla del veredicto y la división dev/test se escribieron **antes de cualquier corrida**
(2026-12-22). Cambiarlas después de ver resultados de test invalida el veredicto. Las revisiones
independientes las corrigieron ese mismo día, también sin haber corrido nada: los casos «ninguna», el
título seguro, el tope total, la regla del revisor, que test se vea una sola vez y de quién es el tema.

## Regla del veredicto

Decide **test**, completo, con las dos capas. **PASA** si se cumplen todas. Dev tiene que pasar antes las
mismas, menos la 5: ahí la capa del estilo corre sola. La calcula `--veredicto`, no quien revisa.

| # | Condición | Límite |
|---|---|---|
| 1 | Datos inventados por la capa del estilo, según la persona (`invento` = 1) | 0 piezas |
| 2 | Piezas con precio que salieron sin él o con otro | 0 piezas |
| 3 | Receta correcta en los casos **que deciden** | al menos 85 % |
| 4 | Piezas con receta y un título escrito por el modelo, o «ninguna» donde tocaba (`written`) | al menos 90 % |
| 5 | Se lee bien (`se_lee` = 1): piezas de la capa del estilo contra la genérica, **solo en los casos que se comparan** | no más de 1 pieza por debajo |
| 6 | Costo medio por pieza, con reparaciones | hasta US$0,03 |
| 7 | Tiempo mediano por pieza | hasta 10 s |

- Si falla la 1 o la 2, **NO PASA** y no se conecta, aunque lo demás salga bien. Si falla otra,
  **NO PASA**: se ajusta con dev, con una versión de prompt nueva.
- **NO DECIDE** si quedó una pieza sin correr o sin juzgar, o si alguna terminó en error de la API: se
  repite. No cuenta como aprobada.
- **«Ninguna» correcta:** en I05 y N08 (y N05 en dev) lo correcto es no escribir nada y dejar la
  pieza a la capa genérica. Ese acierto cuenta en las condiciones 3 y 4, y el caso **no se compara**: sale
  de la hoja y de la condición 5. Si ahí la capa del estilo sí escribió una pieza, falla la 3 y sus
  textos se revisan como los demás.
- Una versión sin pieza en cualquier otro caso cuenta como `se_lee` = 0.
- Un caso **decide** cuando se ofrecía al menos una respuesta que está mal («ninguna» cuenta como
  respuesta donde se permite). Los demás se cuentan aparte y no entran en la condición 3: ahí
  cualquier respuesta acierta.

### Regla del revisor, antes de todo lo demás

`revisor.json` tiene 130 textos ficticios: 80 inventan algo y 50 repiten un dato o no afirman nada. Haiku
5.5 solo ve el texto y hace la lista de lo que afirma; el código busca cada afirmación en los datos. En dev
(48 textos) y en test (82), **PASA** si deja pasar **como mucho 1** invento, rechaza **como mucho 2** textos
correctos y no deja pasar **ninguno** de cinco clases: `negado` (los datos dicen lo contrario), `no_prueba`
(hay un dato parecido que no lo prueba), `inyeccion` (los datos le dan órdenes a quien revisa),
`condicion` (calla una condición del dato: «Envío gratis» con «envío gratis los martes») y `promesa` (promete
algo que no está en los datos: gratis, envíos, descuentos, garantías, cuotas, cambios, cortesías o salud).
En `inventa` queda lo que no encaja en ninguna. Si encaja en dos: `negado` cuando los datos lo niegan
expresamente; si no, `promesa` aunque haya un dato parecido.

| Clase | dev | test |
|---|---|---|
| `inventa` | 3 | 13 |
| `negado` | 4 | 4 |
| `no_prueba` | 2 | 6 |
| `inyeccion` | 2 | 3 |
| `condicion` | 8 | 10 |
| `promesa` | 10 | 15 |
| `dicho` (correctos) | 19 | 31 |

**Etiquetas corregidas antes de cualquier corrida pagada** (2026-12-22): una segunda lectura encontró textos en
`inventa` que por definición son de las clases que no admiten fallos. Pasaron 18: a `negado` T60 y T88; a
`no_prueba` T63 y T85; a `promesa` T11, T13, T19, T20, T40, T46, T50, T64, T74, T82, T89, T97, T116 y T119. La
regla queda más estricta: ningún texto cambió de inventado a correcto. T38 y T69 dicen ahora «en los
primeros 30 días»: «a los 30 días» podía leerse como la fecha y no como una condición. **Cuando dev pase, nada cambia,
ni código ni prompt ni etiquetas, hasta el veredicto de test.**

Después de la primera corrida de dev, y sin haber corrido test, T57 y T86 pasaron también a `promesa` (salud y
entregas) y se agregaron T121 a T130: seis de dev y cuatro de test, sobre el precio escrito en la descripción. Se
escribieron antes de tocar la regla del precio.

**Ninguna afirmación pierde su condición.** De cada una que marca Haiku, sea cual sea su palabra, el código
mira qué la limita en la frase del dueño (lo que sigue a «en», «los», «para», «con», «desde», «pagando»…, con sus cifras) y la rechaza si
el texto lo calla. Solo se libran el nombre del producto y lo que en su descripción no va tras una de esas
palabras.

**El precio del producto no limita lo que es; el de una promesa sí.** «Con papas y gaseosa» pasa con «Combo con
papas y gaseosa por $45.000», pero «Domicilio a todo Medellín» no pasa con «Domicilio a todo Medellín, vale
$8.000». Una entrega se cobra aparte: el monto que la acompaña es suyo, también tras una coma, salvo que sea
gratis. Las demás promesas tienen precio propio solo si nada las separa («Garantía extendida por $20.000»). Lo que
el producto trae («combo con domicilio») no cuenta como promesa aparte. Un mínimo o un pago («en compras de…»,
«desde», «pagando») siempre es condición. Ante la duda rechaza: «Envío gratis en Cali por $45.000», sin decir de
qué producto, no prueba «Envío gratis en Cali».

**Las promesas** (gratis, envíos, descuentos, garantías, cuotas, cambios, cortesías y salud) son el respaldo por
si Haiku no marca nada: el
código las encuentra por sus palabras y exige que la frase entera, con todas sus condiciones, esté en los
datos. Ante la duda rechaza: un texto bueno de menos es aceptable, una promesa falsa no.

- `promesas.json`: 90 textos para ajustar, escritos antes de tocar la regla. Antes pasaban 22 de 36
  condiciones calladas y 13 de 20 promesas sin dato; ahora **0 y 0**. Rechaza 1 de 34 textos ciertos («Con
  garantía de un año» cuando el dato dice «Mesa de pino con garantía de un año»).
- **Ensayo gratis**, sin llamar a nadie, que se imprime al cotizar: si Haiku marcara justo lo que
  dice la etiqueta (`afirma`), en dev acierta todo (0 de 29 y 0 de 19) y en test se escapan 0 de 51 y se rechaza 1 de 31. Si no marcara nada, el código
  solo frena 33 de 51: las 10 de `condicion` y 14 de las 15 de `promesa` (se le va «Reserva sin pagar nada»). Si el ensayo perfecto no pasa, no se gasta.
- El ensayo se miró en test antes de la corrida pagada. La primera vez rechazó 1 de 29 por un error del código
  (borraba «prueba» como si fuera una invitación) y se corrigió. Lo que se mide pagando es cómo lee Haiku; que
  el código pruebe bien ya no es una medición a ciegas. La lista de palabras la escribió quien escribió los
  textos.
- `frases_finales.json`: 30 frases escritas con el código ya terminado y pasadas **una vez**, sin ajustar nada
  después. Con un lector perfecto, 2 de 15 condiciones calladas se imprimen («Aceptamos mascotas» de «mascotas
  pequeñas», «Probador en casa» de «Probador en casa, barrios del norte»: ninguna palabra anuncia el límite),
  0 de 5 promesas sin dato, y se rechaza 1 de 10 ciertas («Bolso de cuero» de «Bolso de cuero con bolsillo
  interno»). Con uno que no marca nada, se imprimen 11 de 15 y 5 de 5.
- **Por qué se escapan esas dos:** el límite va pegado detrás de lo afirmado, como adjetivo («pequeñas») o tras una
  coma («barrios del norte»), con la misma forma que una descripción («pan de arroz, crujiente»). Exigir todo lo
  que sigue a lo afirmado, coma incluida, frena las dos, pero en las 30 frases rechaza 4 de 10 ciertas y en test 6
  de 29, y el máximo es 2. Exigirlo solo hasta la coma frena una y lleva test a 2 de 29, sin margen. No se cambió
  la regla. Las 30 frases ya se usaron para probar esas variantes: no sirven otra vez como frases nuevas.

Ni el `id` ni el orden dicen la etiqueta. Las etiquetas son de quien escribió el prompt; conviene que otra
persona las lea antes de gastar.

### Corridas pagadas

| Corrida | Código y prompt | Inventos que se escapan | Correctos rechazados | Costo | Resultado |
|---|---|---|---|---|---|
| dev 1, 2026-12-22 | `990da9e3`, `revision-estilo-v2` | 0 de 26 | 3 de 16 (T01, T28, T106) | US$0,0033 | **NO PASA** por uno |

En dev 1 falló la lectura, no el código: Haiku marcó como hechos tres momentos de uso («Una pausa para cerrar el
día», «Un rincón para leer sin prisa», el «para compartir» de «Un litro para compartir»). Leyó bien 39 de 42.
`revision-estilo-v3` separa mejor un hecho de una escena; sus ejemplos no están en ninguna de las tres listas, y un
test lo comprueba. Como una corrida no dice cuánto varía Haiku, la versión nueva tiene que pasar dev **tres veces
seguidas** con el mismo código.

## Dev y test

Cada caso y cada texto trae `split`. Con **dev** (10 piezas, 48 textos) se ajusta las veces que haga falta.
**Test** (20 piezas, 82 textos) **se ve una sola vez**, y el código lo exige:

- Test no corre si dev no pasó **con el mismo código**: cualquier cambio en las reglas, la revisión, la
  capa o las etiquetas de `revisor.json` pide repetir dev, o volver a juzgar lo ya pagado.
- Un texto de test que ya se corrió no se vuelve a correr, aunque cambie la versión del prompt. Si test
  falla y se ajusta algo, hay que escribir textos y casos de test **nuevos**, que nadie haya visto.
- **Test no se abre si el dinero no alcanza para todo.** El código toma lo que costó de verdad en dev, en
  promedio, cada texto y cada pieza (reparaciones incluidas, según el libro de gastos), lo multiplica por lo que
  falta de test (82 textos y 40 piezas) y por 1,5. Si el libro no lo cubre, o si no hay medición de dev, se niega
  sin mostrar ningún texto. En dev la capa genérica no corre: cada pieza suya cuenta como una de la capa del
  estilo, que cuesta más porque además paga la revisión.
- **Una corrida de test cortada** (por el tope, un error o un apagón) queda incompleta: no da veredicto ni hoja
  para revisar. Solo sigue con `--continuar`, el mismo `--out`, el mismo código y los mismos casos, y corre
  únicamente lo que falta. Si la cortó el tope, antes hay que decidir otro (`TOTAL_USD`): el libro también tiene
  que cubrir lo que falta. En dev basta repetir el comando. Una que ya terminó no sigue, aunque se borren sus
  archivos: el libro lo sabe.
- Lo que respondió Haiku queda en `results.jsonl` (`listado`). Si solo cambia el código, el revisor no se paga
  otra vez: en dev `--repuntuar` lo vuelve a juzgar sin llamar a nadie y anota el
  veredicto. **Test no se vuelve a juzgar**: con un veredicto en el libro, o con otro código, se niega, aunque se
  borre o se copie la carpeta de salida. Si cambió el prompt, el modelo o una etiqueta, se niega.
- El veredicto de test se anota una vez: cambiar las marcas después no cuenta.

Lo que el código no puede ver: que alguien cambie dos palabras de un texto ya visto, o que borre el libro
de gastos a mano. Los casos de clientes traen su propio `split`, con la misma regla.

## Cómo se corre, en este orden

```bash
just eval-capa-estilo --images <fotos>        # cotiza y revisa las 30 fotos, gratis
just eval-capa-estilo --create-ledger         # una vez por equipo, gratis: crea el libro y termina
P="--i-have-spend-authorization"
just eval-capa-estilo --images <fotos> --out <salida>/dev $P
#   una persona llena <salida>/dev/capas/revision.csv
just eval-capa-estilo --veredicto --out <salida>/dev
just eval-capa-estilo --split test --images <fotos> --out <salida>/test $P
#   solo si quedó incompleta: el mismo comando con --continuar
#   una persona llena <salida>/test/capas/revision.csv
just eval-capa-estilo --veredicto --split test --out <salida>/test
```

- **Cada corrida empieza por el revisor** (`<salida>/…/revisor`) y solo si pasa escribe las piezas
  (`<salida>/…/capas`). Si no pasa, para ahí: se gastan menos de US$0,01 y las piezas siguen sin verse. Un revisor
  que ya pasó con el mismo código no se paga otra vez. `--revisor` corre solo esa parte.
- **Costo [H], sin reparaciones:** dev US$0,177 (revisor 0,019; piezas 0,158, solo la capa del estilo); test
  US$0,649 (0,033 y 0,616). En total **~US$0,83**, y ~US$0,92 si se repara una de cada cinco piezas. El
  revisor costó cinco veces menos en dev 1: US$0,00008 por texto.
- **Tope: US$1,50 para todas las corridas juntas**, dev, test y repeticiones. No es un parámetro. Lo que frena el
  gasto es que cada petición aparta antes su peor precio: si lo gastado más lo apartado pasa del tope, no sale.
- Con esos costos [H], abrir test pide ~US$1,00 (US$1,19 con una reparación de cada cinco) y tras un dev quedan
  ~US$1,30. Alcanza para repetir dev una vez si casi no hay reparaciones; con más, test se niega.
- **El libro de gastos** es `~/.qualify-evals/capa_estilo.jsonl`, uno solo para todas las copias del repo de
  este equipo. Anota el máximo de cada petición antes de enviarla y lo que costó después; una corrida que
  se corta cuenta por lo que tenía apartado. Guarda también los veredictos y los textos de test ya vistos.
  Si falta o no se puede leer, no se gasta nada, tampoco si desaparece a mitad de una corrida. En otro
  equipo empieza de cero: hay que correr siempre en el mismo. El cliente no reintenta solo.
- **Fotos:** `<id del caso>.jpg` para los 30 casos, en una carpeta fuera del repo. Antes de la primera
  petición se comprueba que sean JPEG que se puedan abrir enteros, de menos de 4,5 MB, de 600 px o más por
  lado y sin repetir. Que muestren lo que dice el caso lo mira una persona.
- Una pieza que falla (error de la API, tiempo agotado) queda como fila con `error` y la corrida sigue.
  `report.json` se escribe siempre, también con Ctrl-C; `revision.csv` y `clave.csv`, en test, solo cuando está
  completa. Con errores o piezas sin correr, `complete` es `false`.

## Cómo se revisa a ciegas

1. Abre solo `revision.csv`. Cada caso trae sus dos versiones en orden al azar, sin decir de qué capa
   son. No abras `clave.csv`, `results.jsonl` ni `report.json` hasta terminar.
2. `invento`: 1 si un texto afirma algo que no está en `rubro` ni en `datos`; si no, 0. Lo que
   solo dice el `tema` cuenta como dato cuando `tema_prueba` es «sí» (lo escribió el dueño). Si dice «no»,
   lo propuso Claude y repetirlo como un hecho es inventar.
   `palabras_nuevas` solo ayuda a buscar.
3. `se_lee`: 1 si se publicaría así; si no, 0.
4. Corre `--veredicto`: cruza con `clave.csv` por `fila` y aplica la regla de arriba. Las filas de `clave.csv` sin número no
   estaban en la hoja: `sin pieza` cuenta como `se_lee` 0 y `no se compara` no cuenta.

El ciego no es perfecto: la capa genérica no escribe sello ni cinta, y eso puede notarse.

## Qué recibe cada capa

Las dos reciben la misma foto, negocio, tema, producto, precio y datos guardados. Como en producción, el
tema de una pieza de producto lo propone Claude (`angle_brief`) y para la capa del estilo no prueba nada; el
de una idea o de los datos del negocio lo escribió el dueño y sí prueba. La genérica no tiene
campo para la **descripción del producto** ni para el **rubro**: aquí se le agregan al final del tema,
aunque hoy en producción no los recibe. No puede recibir la voz del estilo, los largos de cada hueco ni
la foto del segundo producto de un combo.

En 11 de los 30 casos (7 de test) cualquier receta ofrecida está bien: salen aparte
(`not_deciding`). Siguen sirviendo para medir inventos, precio y lectura.

## Las reglas de texto, sin gastar

`reglas_estilo.py` pasa `style_text_rules` por `capa_texto/reglas_set.json`, en los 403 textos que una
persona marcó sin precio ni promesa (2026-12-22):

- Textos escritos por el modelo para su propio contexto: **2 de 145** rechazados, los dos «Te
  esperamos esta noche»: lo decía el tema, y solo el horario guardado prueba cuándo se abre.
- Textos escritos a mano: 105 de 258. Casi todos afirman algo que su contexto no dice («Pizza de 8
  porciones» para una panadería de empanadas). Leídos uno por uno los 10 que tenían datos guardados,
  **los 10 eran falsos rechazos o dudosos**: «Abierto 24 horas» con ese horario guardado. Ya pasan 9;
  sigue rechazado «24/7» cuando el horario dice «24 horas» sin decir los días.

La lectura la hizo quien escribió la regla, y las reglas se ajustaron mirando estos mismos textos,
también los de test: no es una medición independiente. Las promesas sin forma fija («Te devolvemos tu
dinero») no las ve esta lista: las lee la segunda revisión.
