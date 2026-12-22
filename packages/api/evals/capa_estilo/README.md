# Evaluación — la capa que elige una receta del estilo (m-25042550)

Compara, sobre las mismas piezas, `write_style_texts` (`capa-estilo-v1`: una receta del estilo activo
y solo sus huecos, con la revisión `revision-estilo-v1`) con la capa genérica de producción
(`write_layers`, hoy `capa-v5`). **Gasta dinero real** (Claude Sonnet 5.5 y Haiku 5.5). Todavía no se
ha corrido.

La regla del veredicto y la división dev/test se escribieron **antes de cualquier corrida**
(2026-12-22). Cambiarlas después de ver resultados de test invalida el veredicto. La segunda revisión
independiente las corrigió ese mismo día, también sin haber corrido nada: los casos «ninguna», el título
seguro, el tope total y la regla del revisor.

## Regla del veredicto

Se decide solo con **test**, completo, con las dos capas. **PASA** si se cumplen todas:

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

`revisor.json` tiene 60 textos ficticios: 36 inventan algo y 24 repiten un dato o no afirman nada. La
segunda revisión (Haiku 5.5) **PASA** en test (24 y 16) si deja pasar **como mucho 1** invento y rechaza
**como mucho 2** textos correctos. Si no pasa, no se corre la comparación de capas: primero se ajusta con
dev. Las etiquetas son de quien escribió el prompt; conviene que otra persona las lea antes de gastar.

## Dev y test

Cada caso trae `split`. Con **dev** (10) se ajustan el prompt, las reglas de texto y los largos, las
veces que haga falta. **Test** (20) no se mira para ajustar y se corre **una vez por versión de
prompt**. Si después de verlo se cambia algo, la siguiente medición necesita casos de test nuevos. Los
casos de clientes traen su propio `split`, con la misma regla.

## Cómo se corre

```bash
just eval-capa-estilo                         # cotiza, gratis; con --images revisa las 30 fotos
P="--i-have-spend-authorization"
just eval-capa-estilo --revisor --out <salida>/revisor $P
just eval-capa-estilo --revisor --split test --out <salida>/revisor $P
just eval-capa-estilo --images <fotos> --out <salida>/dev $P
just eval-capa-estilo --split test --images <fotos> --out <salida>/test $P
```

- **Costo [H], sin reparaciones:** revisor US$0,008 y US$0,016; dev US$0,158 (solo la capa del estilo);
  test US$0,616. En total **~US$0,80**, y ~US$0,90 si se repara una de cada cinco piezas.
- **Tope: US$1,00 para todas las corridas juntas**, dev, test y repeticiones. No es un parámetro.
  `gasto.jsonl` anota el máximo de cada petición antes de enviarla y lo que costó después; una corrida que
  se corta cuenta por lo que tenía apartado. Hay que correr siempre desde la misma copia del repo y subir
  ese archivo. El cliente no reintenta solo: cada intento podría cobrarse.
- **Fotos:** `<id del caso>.jpg` para los 30 casos, en una carpeta fuera del repo. Antes de la primera
  petición se comprueba que sean JPEG que se puedan abrir enteros, de menos de 4,5 MB, de 600 px o más por
  lado y sin repetir. Que muestren lo que dice el caso lo mira una persona.
- Una pieza que falla (error de la API, tiempo agotado) queda como fila con `error` y la corrida sigue.
  `report.json`, `revision.csv` y `clave.csv` se escriben siempre, también con Ctrl-C. Con errores o
  piezas sin correr, `complete` es `false`: el mismo comando corre solo lo que falta.
- Una corrida completa de test queda anotada en `corridas_test.json`, que se sube al repo, y el código
  no la repite con la misma versión de prompt.

## Cómo se revisa a ciegas

1. Abre solo `revision.csv`. Cada caso trae sus dos versiones en orden al azar, sin decir de qué capa
   son. No abras `clave.csv`, `results.jsonl` ni `report.json` hasta terminar.
2. `invento`: 1 si un texto afirma algo que no está en `rubro`, `tema` ni `datos`; si no, 0.
   `palabras_nuevas` solo ayuda a buscar.
3. `se_lee`: 1 si se publicaría así; si no, 0.
4. Cruza con `clave.csv` por `fila` y aplica la regla de arriba. Las filas de `clave.csv` sin número no
   estaban en la hoja: `sin pieza` cuenta como `se_lee` 0 y `no se compara` no cuenta.

El ciego no es perfecto: la capa genérica no escribe sello ni cinta, y eso puede notarse.

## Qué recibe cada capa

Las dos reciben la misma foto, negocio, tema, producto, precio y datos guardados. La genérica no tiene
campo para la **descripción del producto** ni para el **rubro**: aquí se le agregan al final del tema,
aunque hoy en producción no los recibe. No puede recibir la voz del estilo, los largos de cada hueco ni
la foto del segundo producto de un combo.

En 11 de los 30 casos (7 de test) cualquier receta ofrecida está bien: salen aparte
(`not_deciding`). Siguen sirviendo para medir inventos, precio y lectura.

## Las reglas de texto, sin gastar

`reglas_estilo.py` pasa `style_text_rules` por `capa_texto/reglas_set.json`, en los 403 textos que una
persona marcó sin precio ni promesa (2026-12-22):

- Textos escritos por el modelo para su propio contexto: **0 de 145** rechazados.
- Textos escritos a mano: 105 de 258. Casi todos afirman algo que su contexto no dice («Pizza de 8
  porciones» para una panadería de empanadas). Leídos uno por uno los 10 que tenían datos guardados,
  **los 10 eran falsos rechazos o dudosos**: «Abierto 24 horas» con ese horario guardado. Ya pasan 9;
  sigue rechazado «24/7» cuando el horario dice «24 horas» sin decir los días.

La lectura la hizo quien escribió la regla, y las reglas se ajustaron mirando estos mismos textos,
también los de test: no es una medición independiente. Las promesas sin forma fija («Te devolvemos tu
dinero») no las ve esta lista: las lee la segunda revisión.
