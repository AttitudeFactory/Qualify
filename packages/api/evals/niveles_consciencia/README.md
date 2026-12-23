# Medición de niveles de consciencia + ventajas del negocio (m-25026482)

Mide el cambio de la rama `feat/m-25026482-niveles-consciencia` (los cinco niveles de
Eugene Schwartz en «10 variaciones», en el copy y en el video por partes, alimentados por
`brand_kits.business_perks`) contra la línea base `a6667370` (main antes del cambio), con
los mismos casos.

```bash
just eval-niveles --suite identity                       # gratis: partes == las de main sin ventajas ni nivel
just eval-niveles --suite angles --split dev --cap-usd 0.80
just eval-niveles --suite angles,copy,parts --split test --cap-usd 2.00
```

En un worktree sin `.env`: `--env-file /ruta/al/.env` del checkout principal. Gasta dinero
real (Claude), nunca en CI; para antes de una llamada que pueda pasar `--cap-usd` y deja
la lista de lo omitido en el resultado. Sin claves `LANGFUSE_*` corre sin trazas y lo dice.

## Suites

| Suite | Casos | Base | Nuevo |
|---|---|---|---|
| `identity` | 6 briefs × (sin ángulo, con ángulo) | `parts_ai.py` en `a6667370` | `parts_ai.py` actual, sin ventajas ni nivel — debe salir idéntico byte a byte |
| `angles` | `cases.json` → `angle_cases`: 7 productos (comida 3, inmobiliaria 2, viajes 2), 4 dev / 3 test | el prompt de `a6667370` una vez por producto (no lee ventajas) | el prompt actual con las ventajas de la marca y sin ninguna |
| `copy` | `../copy_ai/cases_niveles.json`: 7 ángulos escritos a mano (los 5 niveles en comida, 2 en inmobiliaria) | `angle_brief` de `a6667370` (siempre venta, precio siempre) + kit sin ventajas | `angle_brief` actual (objetivo por nivel; unaware sin precio) + kit con ventajas |
| `parts` | los 5 ángulos de comida con la historia de `parts_cases` | brief y ángulo sin ventajas ni nivel | con ventajas y nivel |

Modelos: los de producción — ángulos `claude-sonnet-5-6` @ medium (`angles_ai`), copy
`claude-opus-5-6` @ medium (`AnthropicCopyAdapter`), partes `claude-sonnet-5-6` @ medium
(`parts_ai`). Juez: `claude-haiku-5-5` @ low. Precios: tabla versionada `v13`.

Los datos son los casos ya anonimizados del repo (nada sale de la base de datos). La
agencia de viajes es la de `reels_ai` (Cusco, Perú): es la única marca de viajes en los
casos; sus ventajas se escribieron para esta medición a partir de su biografía.

## Reglas escritas ANTES de juzgar

**Chequeos deterministas** (`qualify_api.evals.awareness_levels`), sobre las palabras que
lee el cliente (gancho y CTA de un ángulo; gancho, texto, CTA y guion de un copy; las
descripciones de un video):

- *Reparto*: un juego de 10 debe traer 2 por nivel; se cuentan las etiquetas faltantes o
  inválidas tal como las respondió el modelo.
- *Regla del nivel*: unaware — ni precio, ni moneda, ni oferta; product_aware — al menos un
  dato de fricción (horario, precio, pago, dirección, domicilio) que sí esté en los datos;
  most_aware — gancho ≤ 8 palabras y CTA ≤ 5. problem_aware y solution_aware solo los lee
  el juez.
- *Dato inventado*: un horario, precio, forma de pago, dirección, domicilio o descuento
  que no está en las ventajas, en el producto ni en la marca (números comparados como
  números, palabras por su raíz).
- *Usa una ventaja*: al menos 60 % de las raíces de una ventaja aparecen en la idea.

**Juez** (`JUDGE_RUBRIC`, versión `juez-niveles-v2`; la v1 contaba atributos del producto como datos inventados — se corrigió con el piloto de dev, antes de tocar test): una lectura **ciega** (no ve el nivel
declarado: infiere el nivel, nota de calidad 1–5, datos inventados, ventajas usadas) y una
**informada** solo para ideas con nivel (¿cumple la regla de SU nivel?). La base no tiene
niveles: su reparto es el que infiere el juez.

**Barra por nivel (en test):** «fiable» si el juez dice que cumple su regla en ≥ 80 % de
las ideas y la tasa de datos inventados (la mayor de determinista y juez) es ≤ 5 %. Un
nivel bajo la barra se reporta «no fiable», no se esconde en un promedio. Calidad: el
cambio no empeora si la nota media del juez baja menos de 0,25 frente a la base.

## Resultados

En `results/` y en `docs/modelos-generativos/pruebas.md` (corrida del 2026-11-13).

## NIVELES-002 (2026-11-13) — cambios escritos ANTES de juzgar la segunda pasada

- **Ofertas y servicios inventados** (`invented_offers`, determinista, nuevo): en el título,
  el gancho y el CTA de un ángulo, en todo el texto de un copy y en las partes de un video,
  cuenta «gratis / gratuito / de regalo / regalo / incluido / incluye / descuento /
  promoción / 2x1 / oferta / cortesía / va por la casa / sin costo / obsequio» (oferta) y
  «reserva / apartar / separar / domicilio / delivery / envío / recoger / para llevar /
  cita / visita guiada» (servicio) que no estén en las ventajas, el producto ni la marca
  (por raíz de palabra). Ajustado solo en dev: «regala» como verbo no cuenta («la selva
  regala vistas»); «gratis», «gratuito», «sin costo» y «cortesía» dicen lo mismo y una
  respalda a las otras. «incluye/incluido» también marca descripciones ciertas de un combo:
  se reporta aparte.
- **Juez de partes** (`JUDGE_PARTS_ADDENDUM`, versión `juez-niveles-v2+partes-v1`): solo
  para planes de video. Las partes no muestran cifras por diseño, así que product_aware
  cumple si muestra lo fácil que es venir o pedir con lo que está en los datos (el lugar,
  el mostrador, cómo se atiende, una ventaja), sin cifras. El gancho y el CTA del ángulo
  pasan al juez como datos dados (en NIVELES-001 faltaban y dieron un falso positivo de
  domicilio). La rúbrica de ángulos y copy no cambia (`juez-niveles-v2`), así que esos
  números se comparan con NIVELES-001.

## Resultados guardados

`results/` se versiona, como en `copy_ai` y `mejorar_texto`: los casos son datos
anonimizados o ficticios del repo y las salidas solo hablan de ellos (revisado: sin claves,
rutas, correos ni teléfonos). `proponer_partes` los ignora porque sus casos son frases
reales de clientes; si esta carpeta recibe alguna vez casos reales, `results/` pasa al
`.gitignore`.

## NIVELES-003 (2026-11-13) — cambios escritos ANTES de la tercera pasada

- **Horario mal leído (corregido):** `de las? \d` contaba «de la 57» (la calle del local)
  como un horario. En NIVELES-002 eso dio el «2/6 nombra el horario» del copy unaware: dos
  copias de `results/20261113-154626-copy-n002-copy-all.json` (`niv-bur-unaware`) decían
  «… de la 57». Ahora una hora es «las 2…24» o «la 1».
- **solution_aware, dos chequeos deterministas nuevos** (además del juez, que no cambia):
  `concrete_fact`: el título, gancho o CTA usa al menos una palabra de la descripción del
  producto o de una ventaja que no sea el nombre ni la categoría del producto (no basta con
  repetir qué es). `generic_claims`: «fresco, de calidad, expertos, pensado para ti, el/la
  mejor, delicioso, único, increíble, perfecto, premium, especial, garantizado, confianza»,
  cuando los datos no lo dicen. La barra del nivel sigue siendo la del juez (≥ 0,80).
- La identidad del prompt de partes se compara con el `merge-base` con `origin/main` (las
  partes ya no parten de la v3.1 de `a6667370`).

## NIVELES-004 (2026-11-13, m-25026509) — clips y video por partes, escrito ANTES de correr

```bash
just eval-niveles --suite clipidentity                                    # gratis
just eval-niveles --suite clips --repeat 2 --cap-usd 1.40                 # A
just eval-niveles --suite clips --leftover --repeat 3 --cap-usd 0.35      # el sobrante
just eval-niveles --suite partslevel --repeat 2 --cap-usd 0.45            # B
just eval-niveles --suite clips --levels most_aware,product_aware --repeat 2 --cap-usd 0.55  # C
```

- **Casos** (`cases_clips.json`): comida, inmobiliaria y viajes. Cada caso es el formulario
  que manda el flujo de Clip (`_generator_form`): la frase del dueño, un producto del
  catálogo, su dato «Precio» como lo precarga la pantalla, tipo clip con los medios por
  defecto (5 s, audio, una foto de referencia). Pasa por `awareness_clips.clip_brief`, un
  espejo de `Qualify.creative_provider.build_brief` (un test los compara). El precio de
  viajes (US$180) es **de prueba**: los casos de viajes no traen precio. Brazos: «Sin
  preferencia» (base) y los cinco niveles.
- **Base idéntica a main sin llamar:** `clipidentity` comprueba que las fuentes del prompt de
  copy no difieren de `origin/main` y que un brief sin nivel conserva todo lo que mandó el
  formulario.
- **Chequeos deterministas por pieza:** las puertas del copy (`copy_quality.gates`); precio
  en el copy (`quotes_price`: la etiqueta, su cifra o cualquier monto) en gancho, texto, CTA
  y tomas; ofertas o servicios inventados (`invented_offers`); la regla del nivel
  (`level_rule`, con texto y tomas como cuerpo); exactamente 3 tomas, y cuántas siguen
  siendo filmables (`filmable_shot`: al menos 6 palabras, sin «¡!», «¿?», comillas ni texto
  en pantalla); palabras del texto (para el largo de most_aware).
- **El sobrante a propósito:** dos clips unaware con el precio dentro de la frase del dueño
  («… a 32.900», «… desde 280 millones»). Se cuenta en cuántos el copy lo repite.
- **Juez:** `juez-niveles-v2` más el agregado de clips (`JUDGE_CLIP_ADDENDUM`,
  `juez-niveles-v2+clip-v1`): un clip no tiene guion hablado, se juzgan gancho, texto, CTA y
  las 3 tomas; en most_aware el texto largo cuenta en contra. Partes: el agregado de
  NIVELES-002 (`juez-niveles-v2+partes-v1`).
- **Partes (B):** `PartsBrief.awareness_level`, el camino de la app, con el prompt
  `proponer-partes-v3.4` sobre la v3.2 de main. Base = el mismo caso sin nivel. most_aware no
  tiene línea en las partes: se compara con la base.
- **Barra:** la de siempre. Juez ≥ 0,80 y datos inventados ≤ 5 % por nivel; un nivel con
  n < 8 se reporta «no fiable» por tamaño.

## NIVELES-005 (2026-11-13, m-25026509) — cambio de rúbrica escrito ANTES de juzgar

Las guías de most_aware ya dan medidas (`5a295629`). La rúbrica del juez
(`juez-niveles-v2`: «gancho y llamada a la acción muy breves») y el agregado de clips
(«el texto largo cuenta en contra») no las daban: eran más flojas en el gancho y más duras
en el texto. Con eso el número no compara contra la consigna. Cambia a:

- **`juez-niveles-v3`, regla de most_aware:** el camino más corto a la compra. Gancho de unas
  6 palabras, llamada a la acción de unas 5 con una sola forma de comprar, y un texto de una
  o dos frases (unas 25 palabras) con el producto, el precio si lo hay y cómo comprar. Pasarse
  un poco cumple; sumar otras ventajas, historias o preguntas no cumple; un texto que solo
  llega al mínimo de la marca cumple. Los otros cuatro niveles no cambian.
- **Agregado de clips `clip-v2`:** quita «en most_aware el texto largo cuenta en contra»;
  most_aware se juzga con la medida de su regla.
- **Comparación justa:** las salidas guardadas de most_aware de NIVELES-004 (clips) y
  NIVELES-003 (piezas) se vuelven a juzgar con la v3 (`--rejudge`, solo el juez). El
  «antes» y el «después» usan la misma vara.
- **Chequeo determinista nuevo (`medida_most`):** gancho ≤ 8 palabras, CTA ≤ 7 y texto
  ≤ 35 palabras (las medidas «unas 6 / 5 / 25», con holgura). Aparte va la puerta del copy
  del mínimo de la marca (`reglas_ok`): se reporta cualquier copia rechazada por corta.

## NIVELES-006 (2026-11-14, m-25027151) — rúbrica v4, escrita ANTES de juzgar

La consigna final de most_aware (`78242f75`) acepta en el texto, como parte de «cómo
comprar», la forma de pedir (una o dos que el negocio usa juntas, aunque estén entre sus
ventajas) y, si los datos los dan, cuándo y dónde (horario, el lugar); los datos clave y lo
que pide «Debe mencionar» siempre van. La v3 contaba un horario como falla, y el propio
ejemplo del fundador para este público lo lleva («Abiertos hasta las 11:00 pm en Korner
Club. Pide tu Combo… por la web o directo al WhatsApp…»). Cambia a:

- **`juez-niveles-v4`, regla de most_aware:** gancho de unas 6 palabras, CTA de unas 5 y un
  texto de una o dos frases (unas 25 palabras) con el producto, el precio si lo hay y cómo
  comprar: la forma de pedir (una o dos) y, si los datos los dan, el horario y el lugar.
  También van los datos clave y lo de «Debe mencionar». Pasarse un poco de largo cumple.
  **No cumple:** otra ventaja (parqueadero, mascotas, ambiente, historia de la marca), una
  pregunta, una forma de comprar o un horario inventados, o que falte cómo comprar. Los demás
  niveles no cambian. El agregado de clips (`clip-v2`) y el de partes siguen igual, ahora
  sobre la v4.
- **El «Debe mencionar» llega al juez** como dato dado (antes no lo veía).
- **Chequeos deterministas de most_aware** (`most_checks`), alineados con la v4:
  - ventaja extra: una de la lista que no sea forma de pedir, horario o lugar, ni lo pedido;
  - pregunta («?» o «¿»);
  - formas de pedir: entre 1 y 2;
  - horario inventado: uno que no está en los datos (un horario dado ya no es falla);
  - forma de pedir inventada: un canal que los datos no nombran (p. ej. Rappi sin Rappi);
  - el precio presente cuando el brief lo trae;
  - todo lo de «Debe mencionar» presente;
  - la medida 8/7/35 de NIVELES-005.
- **«Antes» en la misma vara:** las salidas guardadas de most_aware de NIVELES-005 (clips y
  piezas) se vuelven a juzgar con la v4.
- **Excepciones** (`cases_clips.json` → `exceptions`, `--exceptions`): clips most_aware con un
  «Debe mencionar» y una ventaja que es la forma de pedir (Rappi, la línea de WhatsApp).
- **Corrección de fuentes (2026-11-14, escrita antes de volver a juzgar):** los datos que el
  juez y `invented_facts` tomaban como dados no incluían los ejemplos del kit
  (`do_examples`). En viajes, el propio kit dice «Machu Picchu al amanecer, sin correr» y «…
  salimos temprano», y el juez marcó «al amanecer» como horario inventado en 6 de 7 clips. Desde
  aquí los ejemplos del kit cuentan como datos del negocio (clips, piezas y nuevo juicio).
  Las salidas most_aware de NIVELES-005 y NIVELES-006 se vuelven a juzgar con estas fuentes,
  las dos con la v4.
