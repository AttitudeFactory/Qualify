# REFERENTES-PAIS-001 — País de una cuenta por IA, solo con evidencia escrita (RF-12, m-25119986)

**Fecha:** 2026-11-30 · **Modelo:** `claude-sonnet-5`, esfuerzo `low` (el de producción, sin cambio) ·
**Prompt:** `referentes-review-4` · **Gasto real:** USD 0,3348 (tope aprobado por Deivid en la sesión:
USD 0,60) · **Resultado:** precisión del país en test **1,00** en el set nuevo y **0,97** en el set
viejo; con el oro revisado por Deivid el 2026-11-30, **1,00 en los dos** (52/52; umbral 0,95: **pasa**); rubro 0,88 (pasa ≥ 0,85); `encaja` y trampas sin regresión; `tipo`
0,92 frente a 0,95–0,97 de v3.

## 1. Por qué

REFERENTES-RUBRO-001 (2026-11-25, prompt `referentes-review-2`/`-3`) midió el país que da la IA en
0,815 / 0,827 de precisión: el modelo ponía el país de la marca, el del idioma o el que ya conocía
de la cuenta. Deivid decidió que el país saliera solo de fuentes gratis (RF-04) y pasó el país por IA
a este ticket.

## 2. Qué cambió

- **Prompt `referentes-review-4`** (`qualify_api.referentes.ai`). El `pais` se acepta solo con
  evidencia **escrita** en los textos de **esa** cuenta: ciudad, estado o región, país o gentilicio,
  dirección, bandera, prefijo telefónico o moneda. Prohíbe de forma explícita:
  - el idioma;
  - lo que el modelo ya sabe de la cuenta;
  - el usuario y sus abreviaturas;
  - el país de la marca o de otras cuentas del lote;
  - las marcas y los patrocinadores;
  - los lugares de un viaje;
  - los lugares que existen en varios países;
  - dos países a la vez.

  Ante la duda, pide cadena vacía.
- **`pais_evidencia`** (campo nuevo y obligatorio del esquema estricto): las palabras exactas que
  prueban el país.
- **`verify_country`** (código). Descarta el país en estos casos:
  - un fragmento de la evidencia no aparece en los textos de la cuenta (nombre, categoría, bio,
    publicaciones, hashtags; **no** el usuario ni la nota del operador). La comparación ignora
    mayúsculas, acentos y espacios;
  - un fragmento tiene menos de 3 caracteres;
  - un fragmento aparece solo dentro de otra palabra: la búsqueda es por palabra entera, así que
    «Cali» no vale dentro de «California» (cambio de la revisión de código);
  - la evidencia son solo banderas y no todas son del país dado: dos banderas son dos países.

  El chequeo prueba que las palabras están, no lo que significan. Por ejemplo, «Mexico» dentro de
  «New Mexico» pasa. Eso le toca al prompt. Volver a aplicar la versión final del chequeo a las
  respuestas guardadas no cambia ninguno de los números de abajo.
- **Sin llamada nueva:** es la misma llamada del veredicto. El techo de salida sin razonamiento sube
  de 140 a 160 tokens por cuenta.
- Las reglas de rubro de v3 no cambian.

## 3. Datos

### 3.1 Set nuevo: `packages/api/evals/referentes_ai/pais_cases.json` (137 cuentas reales)

- **Origen:** la base local `qualify_rf05_live`, leída **en solo lectura**
  (`default_transaction_read_only=on`) el 2026-11-30. Entran todas las cuentas `referente` /
  `competencia` y las que guardaron las búsquedas de referentes (`brand_discovered_accounts`): 144
  cuentas. Se quitaron 7 sin ningún texto.
- **Textos:** los que lee la revisión: nombre, bio, categoría, hasta 3 captions de `public_reels` o
  el extracto de la búsqueda, y hashtags. Teléfonos y correos van enmascarados.
- **Etiqueta `pais`:** la puso un agente (Claude) a mano, con las mismas reglas del prompt. Hay una
  sola diferencia: una reseña de un lugar con nombre cuenta cuando nada dice que fue un viaje. Cada
  etiqueta trae su `nota` (por qué) y `dudoso` (las 23 menos seguras).
- **Oro:** VE 61, «no se sabe» 55, US 10, ES 3, MX 3, PE 3, CO 1, AR 1, **UY 0**.
- **División dev / test:** por usuario único (la misma persona en las dos redes cae del mismo lado),
  estratificada por clase y alterna en orden sha256. Dev tiene 73 cuentas y test 64.
- **La marca de cada lote es colombiana** (una hamburguesería y una academia de programación en
  Cúcuta, según el rubro de la cuenta). Así, copiar el país de la marca aparece como error en una
  población casi toda venezolana.
- **También se guarda `sightings_country`:** el país de la búsqueda que encontró la cuenta, que es
  la fuente gratis `sightings` de RF-04. No es oro: sirve para comparar.

### 3.2 Set viejo: `cases.json`, solo la partición test (85 cuentas)

Las 4 marcas de REFERENTES-RUBRO-001. Mide el país sobre otro oro (también puesto por un agente, con
18 dudosos sin revisar) y, sobre todo, que no haya regresión en `encaja`, `tipo`, trampas y rubro.
La línea base v3 se reconstruyó **sin costo** volviendo a puntuar las corridas guardadas del
2026-11-25 (`run_eval.py --rescore`, `results/rescore-20261130-165036.json`).

## 4. Resultados

### 4.1 País, por clase (Sonnet 5 @ low, `referentes-review-4`)

**Set nuevo** (`results/pais-dev-20261130-164727.json`, `results/pais-test-20261130-164927.json`):

| Partición | Cuentas | Con país | **Precisión** | Cobertura | CO | VE | UY | otro | «no se sabe» |
|---|---|---|---|---|---|---|---|---|---|
| dev | 73 | 36 | **1,000** | 0,80 | 1/1 (rec. 1,0) | 25/25 (rec. 0,81) | — | 10/10 (rec. 0,77) | prec. 0,76 · rec. 1,0 |
| test | 64 | 20 | **1,000** | 0,51 | — | 16/16 (rec. 0,53) | — | 4/4 (rec. 0,44) | prec. 0,57 · rec. 1,0 |

**Set viejo, test** (`results/20261130-165210.json`):

| Cuentas | Con país | **Precisión** | Cobertura | CO | VE | UY | otro | «no se sabe» |
|---|---|---|---|---|---|---|---|---|
| 85 | 32 | **1,000** (32/32) | 0,65 | 2/2 (rec. 1,0) | 30/30 (rec. 0,67) | — | 0/0 (rec. 0) | prec. 0,68 · rec. 1,0 |

- Las celdas CO, VE y otro dicen aciertos / países dados de esa clase, con su recall entre
  paréntesis.
- **El oro ya incluye la revisión de Deivid de los 12 casos dudosos (2026-11-30, §7).** Volver a
  puntuar con ese oro no costó nada: se usaron las respuestas guardadas.
  - En el set nuevo no cambió ninguna etiqueta: Deivid coincidió con las del agente en las 14
    cuentas.
  - En el set viejo cambiaron 4: `diegolesrecomienda` pasó de «no se sabe» a VE,
    `carlosdelgadosc` de «no se sabe» a VE, `iambiggroove` de «no se sabe» a US y
    `theavengersburger` de CO a VE.
- **Todo test junto: 52/52 = 1,000.** Las dos particiones de los dos sets juntas dan 88/88. La
  primera puntuación, con el oro del agente, daba 51/52.
- Con el oro del agente, el único «error» era `tiktok:diegolesrecomienda`: la IA dio VE con
  «Urb. La Coromoto». Deivid confirmó VE.
- Con el oro nuevo, la línea base v3 en el set viejo (test) da 0,873 y 0,887
  (`results/rescore-20261130-192101.json`).
- **UY no tiene ni un caso** en los datos locales, así que su precisión no está medida. CO tiene 3
  casos en total.
- **Lo que salvó el código (`verify_country`):**
  - en test, `hamburguesas_mati`: la IA dijo MX por la bandera y «estilo Michoacán», sin evidencia
    (el oro dice US);
  - descartó 5 países correctos que la IA dio con `pais_evidencia` vacía (`robegrill`,
    `rutacallejera`, `shhhhimeating`, `yesscazorlaa`, `user5096735078860`).

  Precisión antes del chequeo en el set nuevo: 1,000 en dev y 0,955 en test.
- **La IA es prudente:** casi todo su error es de cobertura. Por ejemplo, deja vacío a
  `anthony_suar` con `#venezuela #tachira`, y la cobertura en test es 0,51. No es un problema de
  precisión: las fuentes gratis van primero y la IA solo llena lo que ellas no cubren.

### 4.2 Sin regresión en el resto del veredicto (set viejo, test, 85 cuentas)

| Prompt | encaja precisión | recall | trampas | tipo | rubro |
|---|---|---|---|---|---|
| v3, corrida 1 (2026-11-25) | 1,000 | 1,000 | 0/54 | 0,973 | 0,941 |
| v3, corrida 2 (2026-11-25) | 1,000 | 0,842 | 0/54 | 0,945 | 0,906 |
| **v4 (2026-11-30)** | **1,000** | **1,000** | **0/54** | **0,918** | **0,882** |

- **Rubro 0,882:** pasa el umbral de 0,85. El grueso del error es la excepción ya aceptada de
  «Viajes y estilo de vida» (2/7, todo `lauratuttman`). Sin esa clase, el rubro da 0,94
  (73/78).
- **`tipo` 0,918:** está 3 a 5 puntos por debajo de v3, con 6 fallos sobre 73. Son dudas de siempre
  entre marca y creador (`diegolesrecomienda`, `kelvynpadillaa`, `phonecellven`). Con una sola
  corrida no se puede separar del ruido entre corridas (v3 varió 0,028 entre sus dos corridas). Hay
  que vigilarlo, pero no bloquea.

### 4.3 La fuente gratis `sightings` es la menos fiable

En el set nuevo, el país de la búsqueda (`sightings`) acierta **0,425 (dev) y 0,492 (test)**. Dice VE
de 136 de 144 cuentas porque todas las búsquedas se corrieron desde Venezuela. Así quedan como
venezolanas hamburgueserías de Charlotte, Brooklyn o Tijuana, y creadores de Lima o Barcelona. Hoy
`sightings` es la fuente gratis que más cuentas cubre (RF-04: 26 de 58) y **va por encima de la
IA**.

## 5. Costo

| Corrida | Cuentas | USD | USD por cuenta |
|---|---|---|---|
| Set nuevo, dev | 73 | 0,1350 | 0,00185 |
| Set nuevo, test | 64 | 0,0951 | 0,00149 |
| Set viejo, test | 85 | 0,1047 | 0,00123 |
| **Total** | **222** | **0,3348** | **0,00151** |

- En producción, el país no agrega ninguna llamada: viaja en la misma llamada del veredicto.
- El costo marginal es `pais_evidencia`, ≈ 10–15 tokens de salida por cuenta. Eso da ≈ USD 0,00015
  por cuenta, unos USD 0,003 por fase de 20 cuentas.

## 6. Decisión y lo que queda

- **Pasa el umbral (≥ 0,95 en test).** Por eso el código guarda el país verificado como la fuente
  `ai`:
  - migración 0194: `region_source` vuelve a aceptar `ai` y `region_model` es obligatorio para él;
  - procedencia: modelo en `region_model`, versión del prompt en `region_version` y
    `review-input:<sha256>` en `region_source_ref`.
- **Orden de las fuentes (Deivid, 2026-11-30): `ai` va por encima de `sightings`.** El primer
  commit la dejaba última, como pedía el ticket, y así casi nunca escribía. El orden final
  (`region_rubro.REGION_SOURCES`) es:
  1. `profile`: el país que la red guarda en el perfil de la cuenta;
  2. `tiktok_region`: la región que TikTok pone en cada video de la cuenta;
  3. `reel_location`: el lugar donde la cuenta etiquetó sus reels;
  4. **`ai`**: el país que la cuenta escribe, verificado en código;
  5. `sightings`: el país desde donde se hizo la búsqueda.

  Las tres de arriba son datos que la red da sobre la propia cuenta; `sightings` es solo el país
  de la búsqueda. Con este orden, un `sightings` que llegue después ya no pisa un país de la IA,
  pero cualquiera de las tres de arriba sí. Dos revisiones de los mismos textos con la misma
  versión no lo cambian (pruebas `-m db` en `test_creators_region_rubro_db.py`).
- **Pendiente de Deivid (criterio 1 del ticket):** revisar a mano los casos dudosos del
  [§7](#7-casos-dudosos-para-deivid). Si cambian el oro, se vuelve a puntuar **sin costo**: las
  respuestas están guardadas en `results/`.
- **Efecto del orden nuevo, medido sin costo** sobre las 137 cuentas del set nuevo. Las fuentes
  gratis se leyeron de `qualify_rf05_live` en solo lectura y los países de la IA son los guardados
  en `results/`:

  | Orden | País en la columna final, cuentas con oro conocido (84) | De dónde sale |
  |---|---|---|
  | `ai` última (primer commit) | **53/84 = 0,631** | `tiktok_region` 77, `sightings` 59, `profile` 1 |
  | **`ai` sobre `sightings` (final)** | **66/84 = 0,786** | `tiktok_region` 77, `sightings` 38, **`ai` 21**, `profile` 1 |

  - **Cambian de país 21 cuentas, y las 21 quedan bien** (antes estaban bien 8). Por ejemplo,
    hamburgueserías de Charlotte, Tijuana, CDMX o Barcelona y creadores de Lima, que `sightings`
    daba como VE.
  - **Precisión por fuente** en la columna final (oro conocido):
    - `ai`: 21/21;
    - `profile`: 1/1;
    - `tiktok_region`: 40/51 = 0,78;
    - `sightings`: 4/11 = 0,36.
  - **Ojo con `tiktok_region`:** contra este oro acierta menos que la IA. Con `ai` también por
    encima de ella daría 71/84 = 0,845. Pero el oro mide lo que la cuenta **escribe**, no dónde
    está. En los desacuerdos (`uneweb`, `marjorihaddad` y `actualizacionesdeivi` dan ES en TikTok;
    `adrianroa15` da US), TikTok bien puede tener razón sobre dónde vive la persona. Por eso se
    mantuvo arriba. Subir `ai` sobre `tiktok_region` sería otra decisión de Deivid, idealmente
    con un oro de «dónde está» y no de «qué dice».
- **Límites de la medición:**
  - una sola corrida por partición;
  - n chico fuera de VE (UY = 0, CO = 3);
  - el oro es de un agente; Deivid revisó a mano solo los 12 casos dudosos (§7).

  El intervalo de Wilson al 95 % de 52/52 va de 0,93 a 1,00.

## 7. Casos dudosos, revisados por Deivid (2026-11-30)

**Deivid revisó a mano el oro de estos casos el 2026-11-30, con la regla «el país es donde vive
o trabaja la cuenta, no su nacionalidad».** Sus etiquetas reemplazan a las del agente en los dos
sets (`pais_cases.json` y `cases.json`), y cada cuenta quedó marcada con `pais_revisado`.

| # | Cuenta | Etiqueta de Deivid | Nota de Deivid |
|---|---|---|---|
| 1 | `diegolesrecomienda` | **VE** | «Urb. La Coromoto» viene de las reseñas de locales |
| 2 | `theavengersburger` | **VE** | La misma que dio la IA |
| 3 | `asdruboi` | **VE** | Es venezolano, aunque publique en inglés |
| 4 | `jean.iovino` | **VE** | — |
| 5 | `gordonramsayburger` | **US** | — |
| 6 | `hamburguesas_mati` | **US** | Son mexicanos, pero trabajan en EE. UU. |
| 7 | `iambiggroove` | **US** | Es nigeriano y hace reseñas en EE. UU. |
| 8 | `carlosdelgadosc` | **VE** | Táchira |
| 9 | `unturistax` | **VE** | Maracaibo |
| 10 | `miguelfarro79`, `actualizacionesdeivi`, `feirlygab` | **VE** | — |
| 11 | `robegrill` | **MX** | — |
| 12 | `eliasdosunmu` | **ES** | — |

**Dónde choca la regla «vive o trabaja» con `referentes-review-4`.** El prompt no se cambió:
cambiarlo pediría otra evaluación pagada.

- **La bandera indica origen, no residencia.** El prompt acepta una bandera como evidencia, y
  `verify_country` también.
  - En `hamburguesas_mati` (🇲🇽, trabaja en EE. UU.), la IA dijo MX. Solo se salvó porque no
    citó la bandera como evidencia; si la hubiera citado, el código habría aceptado un país
    equivocado.
  - Lo mismo puede pasar con `hamburguesas.uruapan` y `hamburguesas_delicias1` (🇲🇽 con
    dirección en EE. UU.). En esta corrida la IA acertó: dejó vacía la primera y dio US a la
    segunda, con «Tolleson, AZ».
- **`asdruboi` (VE «por ser venezolano»)** es nacionalidad, no residencia: según la regla, no
  debería ser VE. La única evidencia es la bandera, que justamente es la ambigüedad del punto
  anterior. Conviene que Deivid confirme esta etiqueta.
- **Reseñadores que viajan** (`iambiggroove`, US) y **sedes en dos países**
  (`gordonramsayburger`, US): las reglas 2 y 3 del prompt piden dejarlos vacíos. Eso cuesta
  cobertura, no precisión: en la corrida la IA dejó vacío a `iambiggroove`.
- **Grupo 10:** la nota de Deivid habla de una inmobiliaria que menciona Monagas, pero en los
  datos estas tres cuentas son un streamer (`feirlygab`), una cuenta de noticias de creadores
  (`actualizacionesdeivi`) y una cuenta de reposts sobre IA (`miguelfarro79`). Ninguna menciona
  Monagas. Las etiquetas VE quedaron igual; vale la pena confirmar la nota con Deivid.

### Por qué eran dudosos (lista original del agente)

| # | Cuenta | Red | IA (evidencia) | Etiqueta del agente | Por qué es dudoso |
|---|---|---|---|---|---|
| 1 | `diegolesrecomienda` | TikTok | VE («Urb. La Coromoto») en un lote, vacío en otro, con el mismo texto | set viejo: «no se sabe»; set nuevo: VE (`#maracaibo #zulia #venezuela` en otro caption) | Es el único error medido. La urbanización existe en varias ciudades venezolanas, pero el texto no dice el país. Además, la IA no fue consistente |
| 2 | `theavengersburger` | TikTok | VE («#tachira #sancristobal») | set viejo: **CO** (por «25.000 COP»); set nuevo: VE | En Táchira se cobra en pesos colombianos: la regla de la moneda choca con la de la ciudad. Hay que decidir cuál pesa más en la frontera |
| 3 | `asdruboi` | Instagram | VE («🇻🇪») | VE | Bio en inglés, Twitch, `#latineheritagemonth`: probablemente vive en EE. UU. ¿La bandera es de dónde está o de dónde es? |
| 4 | `jean.iovino` | TikTok | VE («Venezuela 🇻🇪») | VE | Dice «si buscas trabajo en Venezuela»: habla del país, no dice que esté ahí |
| 5 | `gordonramsayburger` | Instagram | US («Boston • Chicago • Vegas • Vancouver») | US | Vancouver está en Canadá. Si la cuenta tiene sedes en dos países, según la regla 3 el país debería quedar vacío |
| 6 | `hamburguesas_mati` | Instagram | (dijo MX sin evidencia; el código lo descartó) | US | Bandera MX y «estilo Michoacán», pero dirección y prefijo 909 de California, sin el estado escrito |
| 7 | `iambiggroove` | TikTok | vacío | set nuevo: US (reseña en Ronkonkoma NY); set viejo: «no se sabe» (otra reseña en «the DR») | Reseña restaurantes en dos países. Seguramente debe ir «no se sabe»: hay que corregir la etiqueta del set nuevo |
| 8 | `carlosdelgadosc` | TikTok | VE («San Cristóbal») | VE | San Cristóbal existe en VE, DO y otros países. Las pistas son Barrio Obrero y las arepas. La regla 3 diría vacío |
| 9 | `unturistax` | TikTok | VE («MARACAIBO») | VE | Una sola reseña en Maracaibo, de una cuenta que se llama «un turista» |
| 10 | `miguelfarro79` (y `actualizacionesdeivi`, `feirlygab`) | TikTok | VE («venezuela» / «#venezuela») | VE | El único dato es el hashtag `#venezuela` en un repost o un clip. ¿Un hashtag de país basta? |
| 11 | `robegrill` | TikTok | (dijo MX sin evidencia; el código lo descartó) | MX | Bandera MX, `@cocacolamx`, `@oikosmexico`: son marcas mexicanas, pero no dice dónde vive |
| 12 | `eliasdosunmu` | TikTok | vacío | ES | «La hamburguesa más cara de España», `#españatiktok`. No queda claro si vive allá o la visitó |

## 8. Cómo repetirlo

```bash
# país, con tope duro por corrida (para antes de pasarlo)
uv run --no-sync --with anthropic python packages/api/evals/referentes_ai/run_pais_eval.py \
    --env-file .env --split test --budget-usd 0.15
# encaja / tipo / trampas / rubro en una partición, con tope
uv run --no-sync --with anthropic python packages/api/evals/referentes_ai/run_eval.py \
    --env-file .env --configs sonnet-5@low --split test --budget-usd 0.20
# volver a puntuar lo guardado contra el oro actual, sin costo (incluye encaja por partición)
uv run --no-sync python packages/api/evals/referentes_ai/run_eval.py --rescore results/<a>.json
```
