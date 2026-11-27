# RUBRO-001 — Medición del filtro de rubro de «Descubrir cuentas nuevas» (RF-07a, m-25119467)

`[MEDIDO · 2026-11-27 · REGLA SIN IA · PRECISA EN COMIDA Y TECNOLOGÍA, FLOJA EN VIAJES Y HUMOR; PIERDE MUCHO EN COMIDA]`

Mide la regla gratuita de «su rubro» (`creators/discover_accounts.py`, `discover-accounts-3`, commit
`ce2ba19c`) frente a un etiquetado manual. No hubo llamadas pagadas: la regla se reprodujo en SQL de
solo lectura sobre `qualify_rf05_live`, y el etiquetador fue el agente, que leyó la bio, la
categoría, los hashtags y los captions.

## Resumen

- **El motivo (b), perfil:** es preciso en comida (9/10) y en tecnología (9/9). En viajes (5/9),
  humor (4/9) e inmobiliaria simulada (3/5) se cuelan cuentas que nombran el rubro de pasada: un
  emoji 🌎 o 🏡, un hashtag compuesto, o una palabra de categoría en inglés aplicada a hashtags.
- **El motivo (c), captions:** no tuvo ningún colado en 50 cuentas con reels, pero solo decide 1
  cuenta por rubro, porque solo 50 de 3.453 cuentas tienen reels del último año. Cuando aplica,
  deja fuera el 33 % de la comida y el 50 % de la tecnología, por textos en inglés y palabras que
  faltan.
- **Lo que se pierde, sobre todo en comida:** a `food_drink` le faltan las palabras burger,
  hamburguesa, smash y recipe. Se estiman unas 200 cuentas de comida perdidas, cerca del 29 %.
  Entre ellas está `sayonara._burger`, de San Cristóbal.
- **Las candidatas en tecnología:** 0 de 6 son del rubro. «contenido sobre ia tachira» casa con
  `\bia\b`, así que 482 cuentas locales entran como candidatas y gastan créditos al traer sus
  reels.
- **Recomendación:** primero ajustar la taxonomía. Después, IA (`referentes-review-3`, unos USD
  0,0014 por cuenta) solo para las dudosas.

## Tablas

### Precisión de lo mostrado (b + c)

| Negocio | n | Del rubro | Dudosas | No es | Estricta | Sin dudosas |
|---|---|---|---|---|---|---|
| Comida (nibbles burger) | 10 | 9 | 1 | 0 | 90 % | 100 % |
| Tecnología (Mi marca b3dbc01d) | 10 | 9 | 1 | 0 | 90 % | 100 % |
| Viajes (Mi marca 431d7d90) | 10 | 5 | 2 | 3 | 50 % | 62 % |
| Humor (Mi marca 4ef15d6d) | 9 | 4 | 3 | 2 | 44 % | 67 % |
| Inmobiliaria UY (rubro simulado) | 6 | 3 | 1 | 2 | 50 % | 60 % |
| Total | 45 | 30 | 8 | 7 | 67 % | 81 % |

### Motivo (c) sobre las 50 cuentas con reels

| Rubro | Pasa y es del rubro | Pasa y es dudosa | Pasa y no es | Del rubro que deja fuera | Encuentra |
|---|---|---|---|---|---|
| Comida | 18 | 1 | 0 | 9 | 67 % |
| Tecnología | 5 | 2 | 0 | 5 | 50 % |
| Viajes | 0 | 1 | 0 | 1 | 0/1 |
| Humor | 0 | 0 | 0 | 2 | 0/2 |

### Candidatas (sin traer sus reels: los reels se traen con una llamada pagada)

| Negocio | n | Del rubro | Dudosas | No es |
|---|---|---|---|---|
| Comida | 6 | 4 | 2 | 0 |
| Tecnología | 6 | 0 | 1 | 5 |
| Viajes | 6 | 1 | 3 | 2 |
| Humor | 6 | 3 | 3 | 0 |

### Lo que se pierde

- **Comida:** la sonda encontró 240 cuentas fuera, y 5 de cada 6 son del rubro. Son unas 200
  perdidas frente a unas 494 bien mostradas, así que la regla encuentra como mucho el 71 %.
- **Tecnología:** 90 × 4/6 ≈ 60 perdidas, así que encuentra cerca del 92 %.
- **Humor:** unas 15 perdidas, así que encuentra cerca del 88 %.
- **Viajes:** no se vieron pérdidas.
- **Inmobiliaria:** el pool casi no tiene inmobiliarias.
- **Fuera al azar:** 0 de 20 son del rubro.

### Simulación del ajuste de taxonomía (solo perfil, misma muestra)

**Palabras que se agregan:**
- comida: burger, hamburgues, \bsmash, recipe, cooking, y food sin \b;
- tecnología: \btech, coding, gadget;
- humor: comedy y meme. No agregar funny.

**Palabras que se quitan:** 🌎 y lifestyle de viajes, 🏡 y property de inmobiliaria.

**Resultado:**
- comida: recupera 8 de las 13 cuentas que se perdían, sin colados nuevos;
- tecnología: recupera 6 de 6, sin colados nuevos;
- viajes e inmobiliaria: salen 2 colados en cada uno, sin perder ninguna cuenta;
- humor: con funny entran 4 colados, por eso queda fuera.

## Patrones de error

1. **Faltan palabras:** casi todas en inglés (burger, recipe, tech, coding, comedy, meme) y en
   hamburguesa. Además, \bfood no casa con «#nycfood».
2. **Se cuela lo que nombra el rubro de pasada:**
   - un emoji (🌎 en Daily Mail, 🏡 en una cuenta de recetas);
   - un hashtag compuesto (childfreelifestyle, restauranthumor);
   - un hashtag de un solo reel («viajar» en una hamburguesería);
   - una palabra de categoría en inglés en un hashtag (propertymanagementflorida).
3. **Textos en inglés:** se pierden en (b) y en (c).
4. **Términos ambiguos:**
   - «ia» en «contenido sobre ia tachira» casa con `\bia\b`;
   - «inteligenciaartificial» sin espacio no casa;
   - la regla no lee el handle (anniefoodie, hamburguesas_mati).
5. **Candidatas sin datos:** muchas cuentas de TikTok no tienen bio ni reels, y ni la regla ni la
   IA las pueden juzgar.

## Costo de la IA solo para las dudosas (estimado, no ejecutado)

- **Configuración:** `referentes-review-3`, `claude-sonnet-5`, esfuerzo low, lotes de 30. Cuesta
  US$2 por millón de tokens de entrada y US$10 por millón de salida.
- **Costo medido el 2026-11-25:** USD 0,4287 por 322 juicios, es decir, unos USD 0,0013–0,0014
  por cuenta. Por cuenta son unos 400 tokens de entrada y unos 60 de salida.
- **Por negocio:** con 100–200 dudosas por rubro, son USD 0,15–0,30 la primera vez, si se guarda
  en `creators.rubro` con procedencia.

## Otros hallazgos

- **Motivo (a):** `creators.rubro` está vacío en todo el pool, así que (a) hoy nunca aplica.
- **Negocios sin `connect.sector`:** Inmobiliaria UY y PuntoServis no lo tienen, así que la
  pantalla no les aplica ningún filtro de rubro y les muestra todo el pool.
- **De dónde sale el motivo (b):** el 85 % de las cuentas que entran por (b) no tienen bio. Lo que
  casa son los hashtags que vieron las búsquedas.

Datos: `medicion-rubro-descubrir-cuentas-20261127.csv` (140 de la muestra y 49 juicios de reels).

## Después del ajuste

`[MEDIDO · 2026-11-27 · MISMA MUESTRA · REGLA DE LA VUELTA 11]`

Es la misma muestra de 140 filas (las 140 `muestra` del .csv), con las mismas etiquetas. La juzga
la regla nueva (`creators/discover_accounts.rubro_evidence`): las palabras de `filter_keywords`, el
nombre y el handle como parte del perfil, y sin `\bia\b` en los términos de búsqueda. Se leyó en
solo lectura de `qualify_rf05_live` (bio, categoría, hashtags, nombre, handle, captions del último
año y términos), sin llamadas pagadas. Script: `remeasure.py` del agente, fuera del repositorio.
La regla anterior es la columna `regla` del .csv.

**Las palabras son solo del filtro.** `discovery_seed.NICHE_TAXONOMY` no cambió, así que la búsqueda
de «Negocios parecidos al tuyo» lee lo mismo que antes. El ajuste vive en
`discover_accounts.FILTER_EXTRA` / `FILTER_DROP` / `TERM_AMBIGUOUS`. La revisión de código del
mismo día agregó tres exclusiones que no cambian ninguna cifra de esta muestra:
- `food` no cuenta en «petfood», «dogfood», «catfood» ni «foodbank»;
- `\btech` no cuenta en «techno» ni «technique»;
- `\bfit` no cuenta en «fitzgerald», ahora que se lee el handle.

### Precisión de lo mostrado (b + c)

| Negocio | Antes: del rubro / n | Antes: estricta · sin dudosas | Después: del rubro / n | Después: estricta · sin dudosas |
|---|---|---|---|---|
| Comida | 9 / 10 | 90 % · 100 % | 19 / 21 | 90 % · 100 % |
| Tecnología | 9 / 10 | 90 % · 100 % | 15 / 17 | 88 % · 100 % |
| Viajes | 5 / 10 | 50 % · 62 % | 6 / 9 | 67 % · 86 % |
| Humor | 4 / 9 | 44 % · 67 % | 7 / 15 | 47 % · 58 % |
| Inmobiliaria UY (simulado) | 3 / 6 | 50 % · 60 % | 3 / 4 | 75 % · 100 % |
| Total | 30 / 45 | 67 % · 81 % | 50 / 66 | 76 % · 89 % |

### Lo que queda fuera siendo del rubro (filas de la muestra fuera de la regla)

| Rubro | Antes | Después |
|---|---|---|
| Comida | 9 | 0 |
| Tecnología | 6 | 0 |
| Humor | 2 | 1 |
| Viajes | 0 | 0 |
| Inmobiliaria | 0 | 0 |

Entran ahora, entre otras, `sayonara._burger` y `hamburguesas_mati` (por el handle),
`woodmanburgers`, `dacasmashburger`, `4neeka`, `janece._` y `anniefoodie` (burger, smash, recipe,
cooking, food), y en tecnología `tatechtips`, `luminair.io`, `ashenbot` y `andresvidoza`.

### Colados que salen y colados nuevos

- **Salen:**
  - en viajes, `dailymail` (🌎) y `childfree.clerb` («childfreelifestyle»);
  - en inmobiliaria, `evtvmiami` («propertymanagementflorida») y `cookinginthemidwest` (🏡);
  - en tecnología, las 5 candidatas que entraban por «ia» en un término local (`luisortega.oficial`,
    `adrianroa15`, `destinosenvenezuela`, `jennof66`, `publico_es`): ya no son candidatas.
- **Nuevos, todos en humor:**
  - `gaminglife199` («gamingmemes»), por `meme`;
  - `tech` en Instagram («building memes.ai»), por `meme`;
  - `technodivine1` (hashtag «comedy» en una cuenta de juegos), por `comedy`.

  Las mismas dos palabras traen 1 cuenta del rubro que se perdía (`venezuelanmemes`). En esta
  muestra, `meme` y `comedy` hacen más daño que bien: **recomiendo quitarlas**, decisión de Deivid.

### Candidatas (sin traer sus reels)

| Rubro | Antes: del rubro / dudosas / no es | Después |
|---|---|---|
| Comida | 4 / 2 / 0 | 3 / 2 / 0 (`littlevenezuelarestaurant` pasa a mostrada) |
| Tecnología | 0 / 1 / 5 | 0 / 1 / 0 |
| Viajes | 1 / 3 / 2 | 0 / 1 / 2 (`soyviajeropodcast` pasa a mostrada) |
| Humor | 3 / 3 / 0 | 1 / 3 / 0 (dos pasan a mostradas) |

### En todo el pool (mismas marcas, sin las cuentas que ya siguen)

| Rubro | Antes: perfil / reels / candidatas | Después |
|---|---|---|
| Comida (nibbles) | 548 / 1 / 97 | 830 / 0 / 126 |
| Tecnología | 811 / 1 / 485 | 932 / 1 / 199 |
| Humor | 242 / 2 / 16 | 298 / 1 / 7 |
| Inmobiliaria | 5 / 0 / 0 | 7 / 0 / 0 |

La consulta tarda **unos 0,6 s** (`EXPLAIN ANALYZE`, página de comida, en caliente), igual que antes
del ajuste.
