# «Mejorar con IA» los textos del video — medición

m-25367364. `run_once.py` mide UNA sugerencia (tres enfoques) del guion del avatar, del texto
en pantalla o de la descripción de un Clip, sobre los 39 casos de `cases.json`: 13 por tipo,
7 de desarrollo y 6 de prueba. Los negocios, productos y textos son INVENTADOS: aquí no hay
datos de clientes. Prompts: `clip-guion-v3`, `clip-texto-pantalla-v3`, `clip-caption-v3`;
modelo `claude-haiku-5-5` con esfuerzo bajo.

```bash
just eval-textos-clip --check-cases                   # gratis, sin red: valida los casos
just eval-textos-clip --count-tokens                  # gratis: contador de Anthropic
just eval-textos-clip --live-once --case guion-01     # PAGA (<= US$0,02): solo con OK escrito
just eval-textos-clip-all --max-usd 0.20 --tag v3 \
  --private-cases packages/api/evals/textos_clip/private/real_cases_v2.json   # PAGA, con tope
```

`--live-all` (`just eval-textos-clip-all`) corre todos los casos de `cases.json` más los de
`--private-cases` (la receta no fija ningún archivo), una llamada por caso a
`ClipTextService` con Haiku. `--max-usd` es obligatorio y no tiene valor por defecto: un medidor
suma los tokens reales de cada llamada con la tabla de precios versionada (`claude_tools.PRICES`)
y, ANTES de cada llamada, se detiene si el gasto acumulado más su peor caso pasaría el tope (Haiku:
la reserva de US$0,02 del servicio; la base: el prompt a dos caracteres por token más
2 500 tokens de salida, dos turnos por el reintento de largo del adaptador; además un envoltorio del
cliente de la base mide CADA llamada, la de reparación incluida: antes de cada una comprueba su peor
caso contra el tope, anota el `usage` real de la respuesta y, si la llamada falla, su peor caso).
`--baseline-captions N`
corre además la base (el caption de la pipeline de copy actual, `claude-opus-5-6` desde el
2026-12-21 y `claude-opus-5-5` antes, con las mismas
funciones del repositorio; solo cambia `max_tokens` a 2 500) en N captions, la mitad reales y la
otra mitad inventados, con el mismo medidor y el mismo tope. Con `--baseline-captions 0` (o sin
la opción) corre solo Haiku. Los casos de pantalla van antes que el resto de su grupo (inventados,
luego reales), para que un corte por el tope no los deje fuera.

`--tag <texto>` (letras, números, `.`, `_` y `-`) agrega un sufijo a los archivos de salida
(`results_fixed-v2.json`, `private/results_real-v2.json`, `private/blind_table-v2.md`,
`private/blind_key-v2.json`), para no pisar los de una corrida anterior. Los de la v1 no llevan
sufijo. Si algún archivo de salida ya existe, `--live-all` no arranca.

Por caso se guarda qué enfoques salieron, cuáles se descartaron y por qué (largo, cifra inventada,
regla dura, datos añadidos), si hubo `text_suggestion_failed`, tokens y costo; al final se agrega
por conjunto (inventados y reales por separado), por tipo y por partición (`dev` y `test`, así
los textos en pantalla reales se leen aparte) contra los umbrales. «Nada en inglés»
es una heurística simple: una lista corta de anglicismos y de palabras funcionales inglesas
(`ENGLISH_WORDS`); no detecta una frase en inglés hecha de otras palabras, eso lo ve la lectura a
ciegas. Salidas: `results_fixed.json` (solo inventados, en esta carpeta) y, solo en `private/`
(ignorada por git), `results_real.json`, `blind_key.json` (la clave de la tabla) y
`blind_table.md` (10 filas mezcladas, sin modelo ni origen, para la lectura del dueño: al menos 5
textos en pantalla cuando hay suficientes, y el resto guiones y captions). Primero se escribe lo de `private/`; si algo real
llegara al archivo de inventados, solo ese se niega (queda en `private/results_fixed-<tag>.json`, la copia que siempre se guarda).

Umbrales (plan): el guion cabe en el 95 % o más; el texto en pantalla nunca pasa de 120; ninguna
cifra inventada (las que la marca dice en su nombre, posicionamiento, audiencia o categoría no
lo son cuando se usan como la marca las usa: ver abajo); ninguna palabra
prohibida; nada en inglés; el 80 % o más de los textos en pantalla con 60 caracteres o menos;
ningún caso sin sugerencia por una cifra que sí está en la marca; y los datos del dueño, ver
abajo (todo se lee sin red); y que 7 de
10 sean usables según el dueño, a ciegas (se lee a mano). Línea de base del caption: el actual,
hecho con Opus. El resultado de la corrida en vivo de la v3 se documenta como `TEXTOS-CLIP-003` en
`docs/modelos-generativos/`; el interruptor `QUALIFY_CLIP_TEXT_AI` no se enciende sin esa medición ni sin el aviso en pantalla de qué dato falta.

Además: el porcentaje de textos de 60 o menos se informa aparte para los casos cuyo límite duro
pasa de 60; la heurística de inglés no cuenta las palabras del nombre del negocio ni del producto;
cada fila guarda la respuesta completa del modelo (los tres textos y los `added_facts`; lo real,
solo en `private/`); y en la tabla a
ciegas el enfoque de cada fila se sortea con la semilla y queda en la clave. El archivo de casos
privados se valida al cargarlo (`split`, ids únicos, claves de marca propias).

Textos reales anonimizados: van en un archivo local con el mismo formato bajo `private/`
(ignorado por git) y se pasan con `--private-cases`; nunca se suben al repositorio.

**Datos del dueño.** `clip_text_data` lee precios, promociones, horas y fechas con su
significado, y `ct.missing_owner_data` compara. «Lo que escribió el dueño» es su texto y, si no
escribió ninguno, «De qué trata». Umbral: en guion y descripción, ninguna versión pierde nada;
en pantalla, ningún precio ni promoción (fechas y horarios perdidos se cuentan aparte,
`on_screen_dates_and_hours_lost`, sin bloquear). Es `null` si no se comprobó ningún dato y falla
si un caso con datos queda sin versiones; `owner_data_enough` pide al menos 3 versiones
comprobadas por tipo de texto y de dato: es un umbral (`thresholds_met`) solo en los inventados;
en los reales va como dato informativo, fuera de `thresholds_met`. Cada pérdida queda con su caso y su dato en
`owner_data_losses` (lo real, solo en `private/`): léelas para separar un fallo del modelo de
uno del lector. `--rescore` conserva la cabecera (casos, modelo y prompts) de lo que produjo las
respuestas y anota `rescored_with_cases`.

**Lo que el lector no ve** (límites):

- Precios intercambiados entre productos, o repetidos: se comparan valores, no a qué producto van.
- Un precio pequeño sin moneda ni palabra de precio («Corte a 8»).
- «24/7», «lun a vie» y otras abreviaturas; «hoy», «mañana» o un mes sin día.
- Un rango de horas sin ninguna señal de hora y que sube («de 6 a 8» a secas), o escrito con
  guion («8-5»).
- El contexto es por frase: «mesa de 4 a 6 el sábado» se leería como horario.

**Cifras que solo están en la marca.** Los minutos en letras («seis y media», «y cuarto», «seis
y treinta») se leen como hora con minutos, y una palabra de descuento junto a la cifra la
descarta. «Desde AÑO» solo es estricto con un múltiplo de 50
(«desde 2000»). Un precio que el dueño no escribió se descarta aunque esté en la marca. Se aceptan cuando cuentan lo mismo («veinte sabores» y «20
sabores»), cuando en las dos son una hora («de seis a ocho» y «de 6 a 8») o cuando son parte del
nombre del negocio o de la categoría. También tras la misma palabra («calle 10»; «desde 1990» y
«fundada en 1990», solo años de 1800 al actual), o cuando la expresión está igual en la marca
(«24/7», «100% algodón», nunca un descuento ni junto a «gratis», «combo», «menú», «promo»,
«ahorra» u otra palabra de precio). Una hora con minutos («6:30») se lee entera y debe ser la
misma. Si las dos horas dicen mañana, tarde, noche, am o pm, deben coincidir, y una cifra seguida
de «gratis» o «garantía» solo vale si la marca lo dice. Nunca junto a moneda o `%`, ni como «2x1»
o «dos por uno».
`failed_by_brand_figure` cuenta contra todos los números escritos en la marca, y
`discarded_brand_figure_other_use` cuántos descartes fueron por usar una de otra forma, para
leerlos a mano.

```bash
just eval-textos-clip --rescore packages/api/evals/textos_clip/results_fixed-v2.json \
  packages/api/evals/textos_clip/private/results_real-v2.json \
  --private-cases packages/api/evals/textos_clip/private/real_cases_v2.json --tag v2b   # sin red
```

**Completar una corrida cortada.** `--live-all --resume <tag> --tag <nuevo>` lee
`private/results_fixed-<tag>.json` y `private/results_real-<tag>.json`, paga solo los casos que
faltan o quedaron en `text_suggestion_unavailable` y escribe el conjunto completo con el tag nuevo,
sin tocar los archivos anteriores. `--max-usd` es el tope del gasto NUEVO; `spend` muestra lo nuevo,
`previous` y `total`, y lo que se anotó por las llamadas fallidas sigue en el total. Se niega si no
coinciden la versión de los casos, el modelo o las versiones de prompt.

Cada fila fallida guarda en `error` la clase del error y el código HTTP, nunca el mensaje. Si las
dos primeras llamadas de una corrida fallan por no disponible, se detiene. Al final, por la salida
de error, se dice si quedó completa o cuántos casos faltan.

```bash
just eval-textos-clip-all --max-usd 0.045 --resume v2 --tag v2b \
  --private-cases packages/api/evals/textos_clip/private/real_cases_v2.json   # PAGA, solo con OK escrito
```

**Retomar y volver a juzgar.** `--resume` se usa siempre con el último tag que se escribió (si ya
completaste `v2` en `v2b`, lo siguiente sale de `v2b`): desde un tag viejo se volverían a pagar
casos. Si cambió el verificador, corre antes `--rescore` sobre los dos archivos del último tag.
