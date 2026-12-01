# Épica — Filtrado de reels estilo TikTok for Business (ampliación de m-24872324)

> **Estado:** en curso (2026-11-25), 11 tickets creados (ver «Tickets en Meegle»). **No es una épica nueva**: amplía
> **m-24872324** «Filtrar reels de inspiradores, competidores y detractores por canal, región y
> objetivo» (Start, P2, creada por Herwin el 26/10, sin tickets hijos; PM y Frontend: Deivid).
> Revisada por `principal-architect` (factibilidad) y por análisis de costo el 2026-11-25.
> Todas las decisiones cerradas el 2026-11-25 (opción de costo B).

## Por qué

Hoy «Ideas para tus reels» (`Qualify/discover_reels.py`) muestra **8 ideas por corrida**, sacadas
solo de cuentas marcadas como `referente` (máx. 12). El dueño no puede filtrar nada. Las cuentas
marcadas como `competencia` no aportan ni un reel. Pero cada corrida ya revisa ~32 reels + 3 por
cuenta y **guarda el veredicto de Claude de todos** en `brand_reel_verdicts` (RLS, no se purga):
hay mucho más que mostrar sin pagar nada.

Deivid pidió el 2026-11-25 filtros «como TikTok Business» (captura de Top Ads) y **descubrir
cuentas nuevas**.

## Filtros

| TikTok | Qualify | m-24872324 | Dato detrás |
|---|---|---|---|
| Industry | **Nicho** fijo a la marca (rótulo, no filtro) | Igual | rubro de la marca |
| Region | **Región** (las 3 del Brand Kit) | Igual | `creators.country_code` (llenado por medir, RF-04) |
| Objective | **Objetivo** — **pospuesto** hasta que Herwin cierre el catálogo | Igual | ninguno hoy |
| — | **Tipo de cuenta**: inspiradores / competidores (+ «Descubrir cuentas nuevas») | inspiradores / competidores / detractores | `brand_account_labels`; RF-07a: `creators`, `creator_sightings` |
| — | **Canal** Instagram / TikTok | Igual | red de `public_reels` |
| (formato) | **Duración** <15 s, 15–30 s, 30–60 s, +60 s | No está | `public_reels.duration_s` |
| Reset | **Restablecer filtros** | Igual | — |
| Likes, Last 30 days, Search by product, Sort by | **Fuera** (Deivid, 2026-11-25, respeta el diseño de Herwin) | Excluidos | — |

**No replicable** (no es público): CTR, CVR, CPA, costo, alcance pagado, retención, demografía.

**Se mantiene:** filtro de producto **estricto** siempre activo, aviso «inténtalo más tarde», los
nombres de R15 m-24854846. Las 6–8 «ideas» de R11 no cambian: lo demás se muestra como «más
reels revisados» y **no pasa por el analizador de producción** (que solo corre sobre las ideas,
`reel_runs.py:1129`).

## Decisiones

1. ✅ «Competidores» = «competencia» (cuentas marcadas `competencia`). Sin «Competencia del sector».
2. ✅ Me gusta, fechas, búsqueda por producto y ordenar por: **fuera**. Sin choque con R10.
3. ✅ **Detractores fuera** (Deivid, 2026-11-25). En el asistente, `detractor` significa «No va
   contigo: no se parece a tu marca» (`creative_wizard_pages.py:3667`); sus reels no se leen ni
   aparecen en el filtro, aunque m-24872324 lo pedía.
4. ✅ **Opción de costo B firmada** (Deivid, 2026-11-25): ≈ +USD 0,6–0,8 por negocio al mes.
5. ✅ **Más de 6 competidores** (Deivid, 2026-11-25): el dueño elige cuáles 6 se leen cada lunes
   (por defecto los 6 primeros de su lista); para cualquier otro, botón «Ver sus reels ahora» que
   lo lee al momento (≈ USD 0,01 por cuenta, dentro del tope diario del negocio). Además, filtro
   **«Cuenta»** (una o varias) en la barra, sobre lo ya guardado, sin costo.

## Historias (bajo m-24872324), en orden de PR

| # | Id | Historia (resumen) | Relación | Área | Prio | Tam | Pago |
|---|---|---|---|---|---|---|---|
| 0 | RF-00 | Medir el llenado de `country_code` y `category` en las cuentas de las marcas (consulta, sin código). ≥70 % → se usa lo que hay | Decide el alcance de RF-04 | datasci | P1 | S | No |
| 1 | RF-01 | Consulta filtrable sobre `brand_reel_verdicts` (`fits` = sí) ⨝ `public_reels` ⨝ `brand_account_labels`: canal, tipo de cuenta, duración, región, nicho; las 6–8 ideas + «más reels revisados» paginados. Sin llamadas pagadas al abrir. Incluye el antiguo RF-03 | Base de m-24872324; respeta R9 y R11 | backend | P1 | M | No |
| 2 | RF-02 | Barra de filtros fija (Canal, Tipo de cuenta, Cuenta —una o varias—, Duración) + «Restablecer filtros»; en el teléfono, chips con hoja desde abajo | Implementa la UI de m-24872324 | ui | P1 | M | No |
| 3 | RF-04 | Región y rubro de cada cuenta: primero gratis (caché de perfiles, `region` de TikTok, ubicación del reel); lo que falte, sumado a la revisión de cuentas que ya existe (`referentes/ai.py`), con procedencia. Posible migración 0182 sobre `creators` (global) | Requisito de Región/Nicho | backend + datasci | P1 | S | Mínimo |
| 4 | RF-02b | Región y Nicho en la barra | Completa m-24872324 | ui | P1 | S | No |
| 5 | RF-05 | Leer reels de cuentas `competencia` en la corrida semanal: las 6 que elige el dueño (por defecto las 6 primeras); botón «Ver sus reels ahora» para cualquier otra (lectura manual por la puerta que paga, dentro del tope diario); gasto separado por etiqueta. Enmienda R4/R8 en `docs/adr-42-ideas-reels-costo.md` | Cubre el criterio 10 de m-24872324 | backend | P1 | M | **Sí** |
| 6 | RF-09 | Insignias: «En ascenso» (`lift` de `creators/metrics.py`) y «Top 10 % de tu rubro» (tras RF-04), con versión | Nuevo | backend + ui | P2 | M | No |
| 7 | RF-07a | «Descubrir cuentas nuevas» gratis: cuentas de la base compartida (`creators`, `creator_sightings`) no marcadas, filtrables por seguidores, región, rubro, mediana de vistas, interacción; botón «Seguir como inspiración / competidor» (lo pulsa el dueño) | Nuevo | backend + ui | P2 | M | No |
| 8 | RF-10 | Comparar 2–3 cuentas con lo ya guardado | Reusa m-24946132 | ui | P3 | S | No |
| 9 | RF-07b | Buscar cuentas nuevas pagando (`PhasedDiscovery`, casi solo TikTok: Instagram no tiene búsqueda de usuarios) solo si 7a da <8 resultados; presupuesto propio 50/día, 200/mes | Puerta medida de R16 m-24854853 | backend | P2 | M | **Sí** |
| 10 | RF-11 | Objetivo: tabla fija `format` → vender / darse a conocer / conversar | Espera catálogo de Herwin | backend + ui | P3 | S | No |

**Tickets en Meegle** (creados 2026-11-25, Backlog, asignados a Deivid, bajo m-24872324):
RF-00 m-25119446 · RF-01 m-25119458 · RF-02 m-25119460 · RF-04 m-25119461 · RF-02b m-25119463 ·
RF-05 m-25119465 · RF-09 m-25119466 · RF-07a m-25119467 · RF-10 m-25119468 · RF-07b m-25119482 ·
RF-11 m-25119483 · RF-12 m-25119986 (país por IA, creado después). «Bloqueado por»: RF-02←01; RF-04←00; RF-02b←02,04; RF-05←01; RF-09←01,04;
RF-07a←01,04; RF-10←02; RF-07b←07a; RF-11←01 (+ catálogo de Herwin).

**Resultado RF-00 (2026-11-25, base local):** 59 cuentas `referente`/`competencia`; 0 % con
`creators.country_code` y 0 % con `creators.category` (en toda `creators`: 0 con categoría, 5
con país). `category` guarda la categoría de la red (`creators/snapshots.py:375`), no el rubro.
58/59 tienen país aproximado en `creator_sightings.country_code` (país de la búsqueda).
Producción no se midió (sin acceso desde esta máquina); Deivid decidió seguir con lo sabido:
**RF-04 con alcance completo** — país gratis primero, rubro inferido con IA dentro de la revisión
de cuentas existente, con procedencia.

**Cobertura tras RF-04 (2026-11-25, base local, solo lectura):** país gratis 0 % → **98 %**
(58/59: 32 por la `region` de los videos de TikTok, 26 por `creator_sightings`); rubro 0 % hasta
que cada cuenta vuelva a pasar por la revisión con IA. Hallazgo: `creator_discovery._tiktok_author`
busca el país en `author.region`, pero TikTok lo trae en `aweme_info.region`.

**Eval REFERENTES-RUBRO-001 (2026-11-25, USD 0,39):** rubro 0,87 en test (pasa ≥ 0,85); país por
IA 0,815 / 0,827 (no pasa ≥ 0,95, inventa el país). Decisión de Deivid: **país solo de fuentes
gratis** en RF-04; el país por IA pasa a **RF-12 m-25119986** (prompt `referentes-review-4` con
evidencia escrita, bloqueado por RF-04). PRs: RF-01 #806, RF-04 #807.

**Muestreo humano y prompt v3 (2026-11-25):** Deivid revisó los 14 casos dudosos de rubro. Reglas:
quien enseña → Educación; deporte y medios generales → Entretenimiento; medio temático → su tema;
el rubro es lo que la cuenta ES; sin evidencia → fuera. `referentes-review-3` las incorpora:
rubro en test 0,941 / 0,906 (v2: 0,894 / 0,847), sin regresión, USD 0,4287. Excepción aceptada:
«Viajes y estilo de vida» 0,57 / 0,43 (n = 7, todo lauratuttman). El país por IA pasa a
`referentes-review-4` en RF-12. #806 fusionado (main 9407a6a6); #807 fusionado (main ee64050b, migración 0182).

**RF-12 construido y medido (2026-11-30, m-25119986, migración 0194; rama
`feat/m-25119986-pais-ia`, sin PR todavía).**

- **Prompt `referentes-review-4`:** el país solo con evidencia escrita de esa cuenta.
  `pais_evidencia` trae las palabras exactas, y el código (`verify_country`) descarta el país si
  no están en los textos de la cuenta.
- **REFERENTES-PAIS-001** (`docs/modelos-generativos/referentes-pais-001.md`, US$0,33):
  - **país:** precisión en test 1,00 en un set nuevo de 137 cuentas reales de la base local y
    0,97 en el set viejo;
  - **rubro:** 0,88;
  - **encaja y trampas:** sin regresión.

  Por eso el país verificado vuelve a guardarse, como fuente `ai`, con modelo, versión y
  `review-input`.
- **Hallazgo:** la fuente gratis `sightings` acierta 0,43–0,49 en ese set. Dice VE de casi todo,
  porque las búsquedas se corrieron desde Venezuela.
- **Decisión de Deivid (2026-11-30): `ai` va por encima de `sightings`.** Esto cambia el orden de
  RF-04. El orden queda así: `profile` > `tiktok_region` > `reel_location` > **`ai`** >
  `sightings`.
  - Las tres primeras son datos que la red da sobre la propia cuenta.
  - Un `sightings` ya no pisa un país de la IA; las tres de arriba sí.
  - Efecto en el set nuevo, medido sin costo: cambian 21 cuentas, las 21 quedan bien, y la columna
    final pasa de 0,631 a 0,786 en las cuentas con oro conocido.
  - `tiktok_region` acierta 0,78 contra un oro que mide «qué escribe la cuenta», no «dónde está».
    Subir `ai` también por encima de ella queda como decisión abierta.
- **Muestreo humano hecho (Deivid, 2026-11-30, regla «vive o trabaja»):** con su oro, la precisión
  del país en test da 52/52. Choque abierto con el prompt: el prompt acepta la bandera como
  evidencia, pero la bandera indica origen y no residencia (§7 de ese documento). Cambiar eso
  pide otra evaluación pagada.

**RF-05 construido (2026-11-25, m-25119465, migración 0183).** Backend completo, sin
llamadas pagadas durante el desarrollo (pruebas sin red con fakes y `-m db` en una base
aislada). La corrida del lunes lee las 6 cuentas `competencia` elegidas
(`brand_account_labels.read_weekly`; sin elección, las 6 primeras por `position`) después
de los referentes. «Ver sus reels ahora» es una corrida `competitor_now` de una cuenta, una
por negocio, cuenta y día local (`referentes/competitors.py`). El gasto queda aparte:
`competitor_reels_list` / `competitor_reels_transcript` en `vendor_usage_events` y
`competitor_credits` / `competitor_cost_usd` en `brand_reel_runs`. El filtro
«Competidores» de RF-01 ya trae sus reels (también los de una lectura manual, aunque no
haya corrida del lunes). Peor caso de la corrida semanal: 130 créditos, antes 88. Costo
estimado: ≈ USD 0,5 al mes por negocio y ≈ USD 0,01–0,02 por cada lectura manual. Detalle
en la enmienda RF-05 de `docs/adr-42-ideas-reels-costo.md`. **La pantalla espera a RF-02
(#810):** el selector y el botón van en `Qualify/discover_reels.py` cuando #810 esté en
`main`.

**RF-13 (m-25120327, 2026-11-25): la barra con las piezas de LiquidOS y una sola lista.**
Pedido de Deivid tras la prueba en vivo. La barra, los desplegables, los chips, la hoja desde
abajo y el cajón «Tus competidores» usan solo botones, popovers y el `drawer` del sistema, con
el skin de Radix. Ya no hay reglas `.q-rf-*` ni el recuadro oscuro detrás de la barra. Desde
el 2026-11-26 hay un panel suave del sistema (`T.CARD_BG`) y cada filtro es un chip de una
palabra. En escritorio, todo va en una fila centrada: los filtros, «Competidores» y «Quitar
filtros». En el teléfono, «Filtros · N» y «Competidores» van lado a lado, y «Filtros» abre una
sola hoja con todos los filtros (`docs/design-system.md` §5.8). Debajo hay **una sola lista
sin encabezados**: primero
las ideas, con «Hacer uno parecido», y después los otros reels revisados, sin ese botón. Se
muestran 16 (`LIST_PAGE`) y «Ver más» trae los 16 siguientes. Se quitaron «Ideas de hace N
días», «Más reels revisados» y sus textos. Los textos de RF-05 que nombraban esa sección ahora
dicen «tus ideas». Sigue sin haber llamadas pagadas: es la misma lectura de RF-01, con
`limit=16`.

**RF-14 (m-25129383, 2026-11-26): «Buscar reels nuevos».** Es la R9 de ADR 42. El botón
encola una corrida `manual` de la marca para el día local del negocio
(`referentes/manual_search.py`). La paga el `reels-worker` con `reel_runs.run`, la única puerta
que paga. Lee las mismas cuentas que la corrida del lunes: los referentes y los 6 competidores
elegidos (`_run_claimed` ya no limita los competidores a `weekly`). Lo ya leído no se paga dos
veces: cuentas leídas hace menos de 24 h, transcripciones y veredictos guardados.

- **Una al día por marca:** se busca la corrida con `ReelRunStore.manual_run`; el `UNIQUE
  (brand_id, trigger, run_date)` de 0117 evita la segunda, aunque lleguen dos clics a la vez.
  Una búsqueda terminada no se vuelve a encolar ese día, encuentre lo que encuentre. Hay una
  excepción: si la compuerta la paró antes del tope del negocio (lecturas pagadas en pausa,
  piso del proveedor), esa búsqueda no ocurrió y el siguiente toque la vuelve a encolar en la
  misma fila. Si falla la revisión y el worker la va a reintentar solo, sigue «buscando». Si
  lleva más de 15 min en cola, el botón se libera y avisa una vez: «La búsqueda está tardando
  más de lo normal. En un rato toca «Buscar reels nuevos» para ver si ya llegaron.» Sin
  brief o sin cuentas, avisa: «Para buscar reels nuevos, primero agrega al menos una cuenta que te
  inspire.»
- **Tope del negocio:** si ya se gastó (150 al día, 600 al mes), no se encola nada y aparece
  «Hoy ya se alcanzó el límite de lecturas de tu negocio. Inténtalo mañana.» (en el mensual, el
  texto mensual de RF-05). Si se alcanza a mitad de la corrida, la compuerta la para
  (`budget_stopped`).
- **Pantalla:** abrir solo lee (`search_state`). Mientras corre, el botón queda ocupado (girador,
  `aria-busy`) y sobre la lista sale «Estamos buscando reels nuevos. La lista se actualiza sola en
  unos minutos.». Un reloj del navegador relee gratis cada 12 s y, al terminar, recarga la lista
  sin mensajes. Si ya se buscó hoy o se llegó al tope, el botón no queda muerto: recarga gratis
  y muestra una sola vez el aviso del día («Ya buscaste reels nuevos hoy. Vuelve a intentarlo
  mañana.») o el del tope. Es un aviso con id fijo: el siguiente reemplaza al anterior.
  Una búsqueda `manual` que termina mal no pone «No pudimos traer ideas nuevas» sobre las
  ideas guardadas.
- **Barra:** en la versión ancha, el botón va después de «Competidores» y antes de «Quitar
  filtros», para que no cambie de lugar cuando aparece ese botón. El ícono es `radar`
  (Deivid, 2026-11-26, en RF-02b; antes era la lupa `search`);
  mientras busca, el texto y el nombre accesible dicen «Buscando…», y el aviso «Estamos
  buscando…» es un `callout` informativo dentro de la única región `role="status"`. Desde
  1000 px de barra lleva texto; entre 760 y 1000 px solo el ícono, para que la fila no se
  parta (medido en vivo: a ~780 px los chips quedan entre 92 y 117 px y «Buscar» no cabe).
  Con RF-02b la fila ancha empieza en 850 px y el texto del botón sigue desde 1000 px. En la
  versión angosta es un tercer botón de solo ícono de 44 px, en la misma fila que «Filtros» y
  «Competidores», con su nombre en `aria-label` y `title`.
- Sin migración y sin llamadas pagadas en las pruebas (fakes detrás de la compuerta real).
  Costo: ≈ USD 0,10–0,15 por búsqueda, aprobado por Deivid para producción.

**RF-07a y RF-07b, pantalla (m-25119467 y m-25119482; flujo de Deivid del 2026-11-27):
«Descubrir cuentas nuevas».** Código: `Qualify/discover_accounts_view.py` (estado y vista),
`discover_accounts_vm.py` (textos, filtros, tarjetas, cuándo se ofrece la búsqueda) y
`discover_accounts_provider.py` (las puertas al backend). `discover_reels.py` solo lleva los
ganchos: las entradas, el `drawer` montado una vez y la vista en lugar de la lista.

- **Entrada** (sobre la barra de RF-02b): en la fila ancha, justo después del botón de lado
  («Competidores» / «Inspiraciones») y antes de «Buscar reels nuevos» (`bar_button`), con el
  ícono `telescope` (no se usa en otra parte de la app y no se confunde con el `radar` de la
  búsqueda ni con el `rotate-ccw` de «Quitar filtros»). Solo el ícono, de 44 px, hasta **1130 px
  de barra**; desde ahí, también las palabras. Cortes: **780 px** fila ancha (ya contaba este
  ícono), **920 px** palabras de «Buscar reels nuevos», **1130 px** palabras de «Descubrir
  cuentas nuevas» (suma en `assets/qualify-creative.css`: 903 + ~178 ≈ 1081 + ~2 %, subido a 1130
  por el peor caso, ~1121). En la barra angosta (Deivid, 2026-11-27: siempre visible, en los dos
  lados y en todos los anchos) va como botón de ícono de 44 px: [Filtros · N | Competidores |
  telescopio | búsqueda]; ya no está en el panel «Filtros». Cortes de esa fila (suma en el CSS):
  «Filtros» muestra sus palabras desde **380 px** de barra (debajo, solo su ícono y, con filtros
  activos, un número pequeño al lado; `soft` si filtra, con «Filtros: N activos» como nombre);
  el botón de lado muestra su ícono desde **320 px** (debajo, solo su palabra). Con ~290 px de
  barra todavía cabe todo entero; más angosto, la
  palabra del botón de lado terminaría en «…» (el telescopio y la búsqueda siempre enteros).
  También queda en el aviso «Aún no elegiste a tus competidores». Al cerrarse, el foco vuelve al botón que lo abrió.
- **Panel: solo filtros.** Un `drawer` del sistema (desde la derecha en escritorio, desde abajo
  en el teléfono, el corte de 640 px del propio `drawer`) con Canal, Seguidores, **Lugar**
  («Todas»; «Tu país (Colombia)», de `tenants.country`; y «Locales (Cúcuta)», las cuentas que
  alguna búsqueda por la ciudad del negocio encontró: `connect.city` contra
  `creator_sightings.city_slug`, sin migración; sin ciudad no se ofrece; la ciudad se escribe
  como la guardó el dueño y, si vino toda en minúsculas o mayúsculas, con mayúscula inicial en
  cada palabra: «Locales (Tachira)», sin adivinar tildes; lo mismo en el «País» de RF-02b), Vistas por video e
  Interacción, con las mismas filas `q-reels-option` de la hoja «Filtros». **Sin filtro de
  rubro para elegir, pero la vista siempre se queda en el rubro del negocio** (Deivid,
  2026-11-27; antes la lista gratis no filtraba por rubro y salían cuentas de otros temas):
  entra una cuenta a la que la revisión de cuentas le dio ese rubro (`creators.rubro`) o, si
  todavía no tiene rubro, una cuya bio, categoría, hashtags o algún término de búsqueda que la
  encontró nombran el rubro (las palabras de `discovery_seed.NICHE_TAXONOMY`, gratis, sin IA).
  Una cuenta con otro rubro, o sin rubro y sin esas palabras, queda fuera. Sin rubro del negocio
  no se muestra ninguna cuenta: «Para mostrarte cuentas de tu rubro, primero elige el rubro de
  tu negocio en tu identidad de marca.». En `qualify_rf05_live` (nibbles burger, comida y
  bebida): 0 de 3.453 cuentas tienen rubro revisado, y con esta regla quedan 650 de las 3.425
  que no sigue (por bio/categoría/hashtags, 549; por términos de búsqueda, 402).
  **Vuelta 10 (Deivid, 2026-11-27): un término de búsqueda solo ya no basta**, porque las
  búsquedas traen ruido (una viajera hallada por «restaurantes», 0 de 8 reels de comida; un
  influenciador local con 2 comidas patrocinadas en 9 reels). Una cuenta sin rubro revisado
  entra si su bio, categoría o hashtags nombran el rubro, o si lo nombran los textos de sus
  reels guardados del último año en **al menos 2 reels y al menos el 30 %**
  (`REELS_RUBRO_MIN`, `REELS_RUBRO_SHARE`): medido ese día, las halladas solo por término
  sacaron 0/8, 0/7 y 2/9 (22 %) frente a 10/10 de un creador de comida, y las de comida con
  bio en español, entre 50 y 100 %. La que solo nombra un término y no tiene reels guardados
  queda como **candidata** (`RUBRO_BY_SEARCH`): «Listo» trae primero las seguras y después
  las candidatas, y una candidata traída solo aparece si sus textos pasan la misma regla (el
  crédito ya se gastó; la pantalla no se ensucia). Con la regla nueva, para nibbles: 548 por
  bio/categoría/hashtags, 1 por sus reels y 97 candidatas (antes 648). De las traídas ese día
  quedan fuera `carlosdelgadosc` (2 de 9, 22 %), `dunia_santos_urbina` (0 de 8) y
  `on_todays_bake` (0 de 7: textos en inglés, las palabras son en español). En los textos de
  los reels no cuentan las palabras de la taxonomía que nombran casi cualquier reel
  (`CAPTION_AMBIGUOUS`: «música», «artista», «casa», «venta de», «app», «hotel», «blogger»…);
  en la bio sí. La consulta calcula el motivo una vez por cuenta y solo lee `public_reels` de
  las que el perfil no decide: medida en `qualify_rf05_live` con `EXPLAIN ANALYZE`, 0,6 s (antes
  1,6 s), casi todo en las expresiones regulares sobre perfiles y términos. **Vuelta 11**
  (RUBRO-001, `docs/modelos-generativos/pruebas.md`): las palabras del filtro se ajustan con la
  medición de 140 cuentas etiquetadas a mano (`FILTER_EXTRA` / `FILTER_DROP`, solo del filtro:
  la búsqueda de «Negocios parecidos al tuyo» sigue con `NICHE_TAXONOMY` sin cambios), el nombre
  y el handle cuentan como perfil y «ia» no se lee en los términos; precisión total 67 % → 79 % (sin `meme` ni `comedy` en humor).
  Un negocio sin rubro (`connect.sector` vacío) nunca ve el pool sin filtrar ni paga lecturas
  por él: ni la vista, ni «Listo», ni «Buscar más cuentas en TikTok», ni las candidatas
  (`provider.page` devuelve la lista vacía sin rubro y `provider.search_more` se niega); ve
  el aviso («Para mostrarte cuentas de tu rubro, primero elige la categoría de tu negocio en tu
  identidad de marca.») con «Elegir mi categoría». **Vuelta 12** (Deivid, 2026-11-27): «Tu
  rubro y tus etiquetas» del Brand Kit (`/brand/kit?seccion=rubro`) tiene ahora el mismo
  selector «Categoría» del flujo de conexión (`SECTOR_OPTIONS`, `_select_field`); muestra la
  guardada y «Guardar» la escribe en `connect.sector` junto al rubro y las etiquetas
  (`brand_finish.save_rubro`, solo esas llaves, por `tenant_session`). No dispara nada más: ni
  búsqueda, ni Claude, ni la siembra de «Negocios parecidos al tuyo» (el selector del flujo de
  conexión sí pide etiquetas a Claude para un influenciador en su paso de rubro; el Brand Kit
  usa su propio borrador y nunca ese evento). El botón del aviso lleva ahí con «‹ Ideas de
  videos» para volver; «Ir a «Tu rubro y tus etiquetas»» abre la sección y pone el foco en el
  selector si no hay categoría; al volver, «Listo» relee la categoría y la vista ya filtra.
  Debajo del título aclara
  que seguir una cuenta solo la guarda en Qualify. En el pie, una línea: «Para mostrarte sus
  reels usamos hasta 12 lecturas de tu mes.», «Quitar filtros» (si hay alguno) y «Listo».
- **Vista en la pantalla principal.** «Listo» cambia la lista de «Ideas para tus reels» por
  tarjetas de reels de cuentas que el negocio no sigue (`creators.discover_accounts`, ordenadas
  por vistas por video): **una tarjeta por cuenta, con su reel más visto**, hecha con el mismo
  bloque de las tarjetas de reels (`_reel_media`: portada que se reproduce en su lugar), el
  @usuario, vistas, antigüedad, lo que se sabe de la cuenta («12 mil seguidores · Colombia ·
  Comida y bebida» y «4,5 mil vistas por video · 3,2 % de interacción»; con millones lleva
  «de»), y **«Seguir como inspiración» / «Seguir como competidor»** (lado a lado si caben, si no
  uno por línea a todo el ancho; sin «Detractor»). Al seguir, la cuenta queda con su etiqueta
  (`follow_account`, con el id del dueño), la vista se cierra y la pantalla va al lado de esa
  cuenta (inspiraciones o competidores) con el filtro «Cuenta» puesto en ella sola
  (`DiscoverReelsState.show_followed`, gratis). Sus reels aparecen ahí cuando pasen por la
  revisión de producto (pendiente de decisión: ver la nota de la sexta vuelta). Arriba, un panel suave con «Estás viendo reels de cuentas que
  aún no sigues.» y **«Volver a tus inspiraciones»** (lado a lado si caben; si no, el botón
  debajo a todo el ancho): vuelve a la lista del lado de inspiraciones. La barra queda igual.
  Sin resultados: «Todavía no encontramos cuentas nuevas con estos filtros.» con «Cambiar
  filtros». Ni «Tu producto» ni «Hacer uno parecido» en estas tarjetas: no hay revisión de
  producto de este negocio para ellas.
- **Reels: lo guardado gratis, y hasta 12 cuentas pagadas una sola vez.** Lo que ya está en
  `public_reels` sale gratis. Para las primeras **12 cuentas** sin reels guardados, en el orden de
  la vista, «Listo» trae su última página (`qualify_api.creators.account_reels`: una página de
  `/v3/tiktok/profile/videos` o `/v1/instagram/user/reels`, **1 crédito** según el catálogo de la
  CLI oficial v1.0.87, sin llamadas reales), una cuenta tras otra, pintando cada tarjeta al llegar
  y con el avance en un `progress_panel` («Trayendo reels de cuentas nuevas: 3 de 12»). Se paga
  **una sola vez por cuenta, para todos los negocios**: si ya tiene reels guardados o ya se leyó
  (`reel_accounts.page1_at`), no se paga; dos toques, dos pestañas o dos negocios a la vez pagan
  una vez (candado por cuenta en el proceso y `try_lock_account` en Postgres, con el estado
  releído bajo los dos). Cada crédito lo reserva la puerta medida dentro del tope del negocio
  (150/600) como `reels_list`; la página queda en `vendor_payloads` y cada reel la cita. Si se
  llega al tope, queda lo que se trajo y sale el texto del día o del mes de RF-05; una cuenta cuya
  lectura falla no aparece; volver a inspiraciones corta la traída en la cuenta siguiente.
- **Reuso en inspiraciones y competidores** (Deivid, 2026-11-27). La lectura queda en
  `reel_accounts` como un recorrido de los días que cubre su página (`covered_days`: hasta el
  último reel de la página, el mismo corte de las corridas —un fijado viejo al frente no cuenta—,
  o 365 si la página es toda la cuenta; se guardan todos los reels de la página, sin recortar). Así, si el dueño sigue la cuenta, la corrida semanal y «Ver sus reels ahora» la
  reusan con su propia regla de frescura (`reel_runs._refresh_need`: recorrido de menos de 72 h
  que cubra sus días) en vez de pagar la página 1 otra vez; pasada esa regla, la leen como
  siempre. Antes de este cambio, una cuenta traída aquí quedaba solo con `page1_at` y la corrida
  la recorría entera de nuevo. Sus reels entran a la revisión de producto normal de la corrida;
  no hay revisiones nuevas.
- **Al seguir, la revisión de esa cuenta** (séptima vuelta, Deivid 2026-11-27). Después de
  llevar al dueño a su lado con «Cuenta» = esa cuenta, se encola la lectura de una sola cuenta
  de RF-05 («Ver sus reels ahora», `competitors.read_now`), que ahora acepta también cuentas que
  inspiran: una vez al día, dentro del tope del negocio; la paga el reels-worker. En
  `reel_runs._read_competitor_now`: la cuenta puede ser `competencia` o `referente` (también
  más allá de las 12 de `MAX_REFERENTES`); el gasto va a los competidores solo si la cuenta lo
  es (features `competitor_*`, `competitor_credits`, `competitor_cost_usd`), si no, a los
  referentes; y los veredictos que encajan con el producto se guardan como **ideas** de esa
  corrida (el filtro estricto de siempre, `_ideas`). `reel_runs.view` suma a las ideas de la
  corrida que se muestra las de las lecturas de una cuenta terminadas en los últimos 7 días
  (`ACCOUNT_IDEAS_DAYS`), sin repetir reels; así aparecen en la lista, fuera de «más reels
  revisados», con «Hacer uno parecido» cuando se puede (`can_replicate`: el enlace del video de
  menos de 20 h o la copia en R2). **No se corre el análisis** de esas ideas (cuesta ≈ USD 0,0055
  por reel); la lectura sí deja, como la corrida semanal, la portada y el video de cada idea en
  R2 (`reel_worker.production_keep_hook`, sin modelo, borrado a los 30 días), así que «Hacer uno
  parecido» no se apaga al día siguiente (vuelta 8, 2026-11-27). Mientras esa revisión está en
  curso, el lado de la cuenta con «Cuenta» = ella ya no muestra «No hay reels con estos
  filtros»: muestra los reels que Qualify ya guarda de esa cuenta (`public_reels`, gratis, los
  12 más vistos) en la tarjeta de siempre, sin «Hacer uno parecido» y con la línea «Lo estamos
  revisando con tus productos.»; sin reels guardados queda solo el aviso. Al terminar, la lista
  se vuelve a leer y las ideas aprobadas toman su lugar (vuelta 9, Deivid 2026-11-27). La frase
  «Estás viendo reels de cuentas que aún no sigues.» va centrada, también junto al botón. Si la
  revisión termina sin nada que mostrar («ninguno encaja», sin reels, un tope o una falla) y
  «Cuenta» es esa cuenta, queda su aviso y, en lugar de «No hay reels con estos filtros», un
  botón suave «Ver todas tus inspiraciones» / «Ver todos tus competidores» que quita «Cuenta».
  Los reels guardados reemplazan la lista solo si «Cuenta» es exactamente esa cuenta, y en
  «tardando» la pantalla sigue mirando la revisión una vez por minuto.
  Costo por cuenta: hasta 8 reels revisados con `claude-sonnet-5` (≈ USD 0,01–0,02) y hasta 2
  transcripciones de Instagram (2 créditos); la lectura se reusa si es fresca (72 h y cubre los
  días). Sobre la lista: «Estamos revisando sus reels con tus productos. La lista se actualiza
  sola en unos minutos.», con un reloj que mira cada 12 s (gratis); al terminar, la lista se
  relee; si ningún reel encaja: «Revisamos sus reels y ninguno encaja con tus productos por
  ahora.»; tope: el texto del día o del mes de RF-05; más de 15 min: «La revisión de sus reels
  está tardando más de lo normal. Vuelve en un rato para verlos.». Sin migración.
- **La barra sobre la vista** (decisión por defecto del coordinador): usar un filtro, el botón de
  lado o la búsqueda mientras se ven las cuentas nuevas cierra primero esa vista y la lista
  vuelve con el cambio. En el teléfono, «Filtros» como ícono lleva al lado un número pequeño
  (`tone_badge`) con los filtros activos; por eso el ícono del botón de lado se ve desde 320 px de
  barra (antes 300).
- **Sin pagar:** abrir el panel, filtrar, mostrar lo guardado, seguir y volver solo leen
  Postgres. Lo único que paga es traer los reels de cuentas nunca leídas y «Buscar más cuentas en
  TikTok».
- En la base de prueba `qualify_rf05_live` (2026-11-27), 10 de 3.453 cuentas tienen reels
  guardados (213 en total), y cada una ya la sigue un negocio.

**RF-02b backend (2026-11-25, m-25119463):** `referentes/reviewed_reels.py` une `creators`
(`region_code`, `rubro`, de RF-04) con `LEFT JOIN` en Postgres y en el gemelo en memoria.
Filtros: `ReelFilters.of(regions=["CO", …])` (ISO-2, una o varias) y `niches=[clave]`.
Opciones: `REGION_OPTIONS` = los tres mercados del negocio (`tenancy.locale.COUNTRIES`:
Colombia, Venezuela, Uruguay) + «Todas»; `brand_niche(tenant, brand)` lee el rubro del Brand Kit
(`connect.sector`; si no hay clave, `rubro_text`) con `tenant_session` y da «Nicho: …».
**Cuentas sin país o sin rubro:** con el filtro apagado («Todas», sin nicho) entran siempre; con
un filtro activo quedan fuera (un dato desconocido nunca coincide). Igual para las ideas. El nicho
**no** se aplica por defecto: la cobertura de rubro es ~0 % hasta que las cuentas vuelvan a pasar
por la revisión, y filtrar por defecto vaciaría la lista. Sin migración, sin llamadas pagadas.

**RF-02b pantalla (2026-11-26/27, m-25119463, rama `feat/m-25119463-region-nicho-ui`):**
estado tras la ronda de diseño de Deivid del 2026-11-27.
- **Dos lados, nunca mezclados.** Sale el chip «Tipo» (Todos / Inspiradores /
  Competidores). La pantalla abre siempre con los reels de las cuentas que inspiran. El
  botón de la barra que decía «Competidores» ahora cambia de lado: muestra solo los reels de
  los competidores y pasa a decir «Inspiraciones» para volver. No existe «Todos». El texto
  dice adónde va; el nombre accesible dice la acción completa («Ver reels de tus
  competidores» / «Volver a los reels de tus inspiraciones»). En el lado de los
  competidores queda `soft`. No lleva `aria-pressed`, porque su texto cambia. Mide lo mismo
  en los dos estados (las dos palabras en una sola celda de grilla, `.q-reels-side`), así
  que la barra no salta. En el teléfono sigue en la fila [Filtros · N | Competidores |
  búsqueda]. «Cuenta» ofrece solo las cuentas del lado que se ve; al cambiar de lado, las
  cuentas elegidas del otro lado se quitan. El lado no es un filtro: no cuenta en «Filtros
  · N» y «Restablecer filtros» lo conserva. Al salir y volver, la pantalla abre otra vez en
  las inspiraciones.
- **«Tus competidores» ya no se abre desde la barra.** Se mudó a «Negocios parecidos al
  tuyo» con el ticket **m-25142823** (Deivid, 2026-11-27), que se fusiona en el mismo PR
  (ver abajo). El estado vacío del lado de los competidores lleva a esa sección
  («Elegir competidores», `?seccion=referentes`, que la abre y la trae a la vista).

**m-25142823 — «Tus competidores» en «Negocios parecidos al tuyo» (2026-11-27):**
- **Dónde:** en la página del Brand Kit (`/brand/kit`, `?seccion=referentes`), arriba de
  la sección «Negocios parecidos al tuyo», antes del tablero (Deivid, 2026-11-27). Es una
  línea con «Tus competidores», «Marca hasta 6 para que cada lunes te traigamos sus reels
  nuevos.», cuántos están marcados («3 de 6 marcados») y el botón «Elegir competidores».
  **Siempre está a la vista.** Si no hay competidores dice «Aún no tienes competidores.
  Márcalos abajo con «Compite contigo» o elígelos aquí.». El asistente no la monta: allí el
  tablero es el paso de marcar cuentas.
- **El panel** (`drawer`; desde abajo en el teléfono, 640 px o menos, y desde la derecha en
  una ventana más ancha) permite:
  - ver la lista;
  - marcar hasta 6 para el lunes;
  - usar «Ver sus reels ahora»: la misma lectura pagada que firmó Deivid, con los mismos
    topes y sin llamadas nuevas;
  - **quitar** un competidor («Quitar»): la cuenta vuelve a «sin clasificar» en el tablero
    (`BrandConnectState.unmark_account`);
  - **agregar** («Agregar competidores»): las demás cuentas del tablero, cada una con
    «Agregar» (nombre accesible «Agregar a @cuenta a tus competidores»;
    `BrandConnectState.move_account`).

  Las dos últimas usan los eventos del propio tablero, así que la etiqueta se guarda igual
  que al tocar una tarjeta (`sync_sort`: `set_label` / `clear_label`). Al guardar se releen
  las filas del panel.
- **Desde «Ideas para tus reels»:** en el lado de competidores hay una línea sobre la lista,
  «Estás viendo los reels de tus competidores.», con el botón «Cambiar competidores». Lleva a
  `/brand/kit?seccion=referentes&volver=/create?modo=ideas&lado=competidores&abrir=competidores`,
  (`volver` va codificado), con la sección a la vista y el panel ya abierto. «‹ Ideas de
  videos» vuelve a los reels en
  el lado de competidores (`?lado=competidores`, que se aplica una sola vez por visita).
  Va en una línea propia con texto, no en la barra: así ningún chip queda solo y el enlace
  aparece solo cuando tiene sentido.
- **Por qué un botón que abre el panel, y no el panel integrado:** reusa el panel tal cual
  (la misma pieza, el mismo estado y las mismas pruebas), no alarga una sección que ya es
  larga, y en el teléfono se ve igual que antes. El cambio en `brand_kit_editor.py` es de
  una línea más el import.
- **Cómo:** las vistas del panel salieron de `discover_reels.py` a un módulo propio,
  `Qualify/competitors_panel.py`: `competitors_section`, `competitors_opener`, el `drawer`
  y las filas. La lógica sigue en `DiscoverReelsState` (`toggle_weekly`, `read_competitor`,
  `refresh_competitors`), así que la pantalla de reels y la sección comparten un solo
  estado. Lo nuevo es `load_competitors`: lee las filas del negocio en sesión al montar la
  sección y de nuevo al abrir el panel, solo con Postgres y sin pagar. La sección monta su
  propio reloj mientras una lectura manual está en curso. La pantalla de reels conserva el
  suyo, para que una lectura empezada en la sección muestre sus reels al terminar.
- **Scroll en teléfono y tablet (prueba en vivo de Deivid, 2026-11-27).** La hoja desde
  abajo (`drawer(side="bottom")`) no hacía scroll: con la hoja «Filtros» abierta a 375 px,
  su columna (cabeza, cuerpo y pie) crecía con el contenido (1479 px dentro de un panel de
  690 px). Así, `.q-drawer-body` nunca hacía scroll y el pie quedaba fuera de la pantalla.
  - **Causa:** el `height: 100%` de la columna no tiene contra qué medirse cuando la hoja
    tiene `height: auto`. El cajón de la derecha funcionaba solo porque mide `100dvh`.
  - **Arreglo** en la regla compartida (`assets/qualify.css`):
    `.rt-DialogContent.q-drawer > .rt-Flex { flex: 1 1 auto; min-height: 0; }` y la cabeza
    y el pie con `flex-shrink: 0`. Vale para todos los `drawer`: la hoja «Filtros», «Tus
    competidores» y cualquier otro que use la primitiva (por ejemplo «Descubrir cuentas
    nuevas», si la usa).
  - Lo protege un test que fija la regla y la estructura de la primitiva.
- **«País»** (el ticket decía «Región») tiene tres opciones. Cada una aparece solo si el
  negocio tiene ese dato. Sin país ni ciudad, no hay chip ni grupo «País».
  - «Todos»: sin filtro de lugar (ux-designer, 2026-11-27: concuerda con «País»).
  - «Tu país»: el país del negocio, `tenants.country` (`reels_discovery.business_country`,
    una lectura por clave primaria con `tenant_session`). Muestra el nombre del país debajo y
    en el chip.
  - «Locales»: la ciudad del Brand Kit, `connect.city` (`reels_discovery.business_city`,
    con `tenant_session`; la misma que usan la búsqueda de cuentas y el brief). Muestra la
    ciudad debajo y en el chip.
  - **Qué cuenta como local** (backend mínimo, sin migración): una cuenta es local si la
    tabla global `creator_sightings` la vio bajo un término de búsqueda que nombra la
    ciudad, con acentos y «ñ» doblados (`reviewed_reels.ReelFilters.city`,
    `term_names_city`, `local_accounts`):
    - en una búsqueda de varias palabras, la ciudad tiene que aparecer como palabras
      completas («comida cúcuta», «restaurantes san cristóbal táchira»);
    - en un hashtag o un usuario de una sola palabra, tiene que ser la palabra entera, o su
      comienzo o su final con al menos 4 letras más («#cucutafood», «comidacucuta»);
    - para una ciudad corta (5 letras o menos: Cali, Coro, Melo, Salto) solo cuenta la
      palabra entera o su final, con al menos 5 letras más («#comidacali»). Así
      «#caliente», «#coronavirus», «#caramelo» y «#saltodealtura» no cuentan.
    Una ciudad metida dentro de otra palabra no cuenta: «calidad» no es Cali, «asalto» no es
    Salto, «corona» no es Coro (lo encontró la revisión independiente). Caso aceptado: «agua
    de colonia» cuenta para Colonia, porque es la palabra entera. El SQL y Python dan lo
    mismo en los 14 casos de prueba y en los 4867 avistamientos de la base local. **No se usa
    `creator_sightings.city_slug` solo:** guarda la ciudad del negocio que hizo la búsqueda,
    así que una cuenta nacional encontrada desde Cúcuta también la llevaría. Base local del
    2026-11-27: 3877 avistamientos con `city_slug`, y solo 579 nombran la ciudad en el
    término (432 de 2948 en «tachira», 147 de 929 en «sancristobal»).
  - Es un `EXISTS` por fila sobre `ix_sightings_account`: gratis y sin migración.
- **Ajustes del ux-designer (2026-11-27):**
  - Sin competidores marcados, el lado de competidores muestra la frase sin el botón
    «Cambiar competidores». El único camino es «Elegir competidores» del aviso vacío: lleva
    al mismo sitio (`CHANGE_COMPETITORS_HREF`) y dice «Elígelos en «Tus competidores»,
    dentro de tu marca. Cuando revisemos sus reels, los verás aquí.».
  - En la barra angosta, el botón de lado va sin ícono. A 375 px cada botón tiene ~133 px y
    «Inspiraciones» con ícono ocupa ~140 px, así que sin ícono no se corta.
  - Los dos enlaces con aspecto de botón son un solo elemento tocable (`as_child` sobre
    `rx.link`), no un botón dentro de un enlace. Siguen siendo navegación de la app, sin
    recargar la página, para que la pantalla de reels se desmonte y `leave` corra.
  - En el panel, el botón para sumar una cuenta dice «Agregar» (nombre accesible «Agregar
    a @cuenta a tus competidores»).
- **Sin «Tu rubro: …».** El rubro del negocio es siempre el mismo y no aportaba (Deivid,
  2026-11-27). Se quitaron `niche_line` y el mapeo «Fitness y salud» → «Ejercicio y salud»,
  que ya no se mostraba en ninguna parte. El catálogo, la base y el prompt no se tocaron.
- **Lo que no cambió:** el ícono `radar` de «Buscar reels nuevos». «Quitar filtros» sigue
  como ícono de 44 px al final de la fila ancha. «Filtros» sigue abriendo desde abajo en el
  teléfono y desde la derecha en una ventana más ancha.
- **Cortes de la barra** (cuenta completa en `assets/qualify-creative.css`). Sin el chip
  «Tipo», el peor caso con un filtro activo es: 88 + 88 + 98 + ~140 («San Cristóbal» en
  «País») + ~140 (botón de lado) + 44 + 44 + 6 × 12 ≈ 714 px. Se suman 56 px de lugar para
  «Descubrir cuentas nuevas» como ícono: 770 → **780 px**. Las palabras de «Buscar reels
  nuevos» aparecen desde **920 px**. Los anchos de «Inspiraciones» y de la ciudad son
  estimaciones; falta medirlos en vivo. Si «Descubrir cuentas nuevas» llega con palabras,
  hay que rehacer la cuenta.
- Sin migración, sin llamadas pagadas.

**RF-09, backend (2026-11-25, `referentes/reel_badges.py`, fórmula `rb-1`):** sin migración
ni llamadas pagadas; se recalcula al leer, desde `public_reels` y `creators` (globales).
«En ascenso»: `lift` de `creators/metrics.py` (cm-1) ≥ 2,0 (el mismo `LIFT_HIGHLIGHT` de
«x2 sobre su media»), con la mediana de ≥ 3 reels medibles de la cuenta en 90 días. Antes
de RF-09 (pantalla) la cifra «xN sobre su media» usaba otra mediana (reels de la corrida,
~30 días, sin madurez) y podía no coincidir con la insignia; desde RF-09 la tarjeta muestra
solo `provenance.value` y `reels.account_lifts` ya no existe.
«Top 10 % de tu rubro»: vistas ≥ percentil 90 de los reels medibles de 90 días de las
cuentas del mismo `creators.rubro`; muestra mínima 30 reels de ≥ 3 cuentas; sin rubro (o
`otro`) nunca hay insignia; la pantalla debe pasar los rubros de la marca
(`DiscoverySeed.niches`) para que «tu rubro» sea cierto: solo se otorga en esos, y una
marca sin rubro conocido no recibe ninguna. Cada insignia lleva su procedencia (reel,
`rb-1`, `cm-1`, ventana, muestra, umbral).
La pantalla llama `reel_badges.reel_badges(...)` sobre los reels que muestra (ver abajo).

**RF-09, pantalla (2026-11-26, m-25119466):** las tarjetas de «Ideas para tus reels» y de
«Más reels revisados» (también las páginas de «Ver más») muestran las insignias. Piezas propias
para no chocar con RF-02b/RF-07 en `discover_reels.py`: `Qualify/reels_badges_vm.py` (puro),
`Qualify/reels_badges_provider.py` (la puerta: `reel_badges.reel_badges` + `brand_niche`) y
`Qualify/reels_badges_view.py` (lo que va sobre la imagen); `reels_discovery.load_ideas` y
`more_reviewed` las llaman, y `_reel_media` pinta `cover_badges` y `cover_marks`.
- **Rótulo e insignia, unidos:** la pastilla «xN sobre su media» y «En ascenso» eran la misma
  idea medida con dos medianas distintas, así que podían contradecirse. Ahora son una sola
  pastilla, «En ascenso · x2,4 vistas» (Deivid, 2026-11-27: la palabra «vistas» dice qué se
  multiplica; clave `lift_views`), cuya cifra es `provenance.value` de la insignia (cm-1,
  90 días). Un reel sin la insignia no muestra cifra: la mediana de la corrida (~30 días) ya no
  se calcula (`idea_lifts` y `StoredIdeas.account_reels` se quitaron, una lectura menos). La
  cifra se dice de una sola forma, sin «media» (revisión de UX, 2026-11-30): en «Detalles»,
  «Vistas frente a lo normal de la cuenta: x2,4»; en el `title` y en el lector de pantalla,
  «2,4 veces las vistas que suele tener esta cuenta» (en el teléfono no hay `title`, por eso
  va también en «Detalles»). Cifra con coma decimal; desde 10, entera («x25»). Con letra
  grande, si la pastilla verde no cabe en la tarjeta, se oculta la cifra y queda solo «En
  ascenso» (solo CSS: la portada es un contenedor y la consulta se mide en `em` de la letra
  de las pastillas); la cifra sigue en «Detalles». Salta cuando la letra crece más que la
  tarjeta (el escalado de texto del teléfono, como el de Chrome en Android); el tamaño de
  letra del navegador agranda la tarjeta y no la pastilla, y el zoom agranda las dos por
  igual, así que en esos casos tampoco se corta.
- **Color y lectura (Deivid, 2026-11-27):** pastillas de color sólido, con el texto y el ícono
  en el paso 12 de la misma familia: «En ascenso» en verde (`grass-7` de fondo, `grass-12` de
  texto, ~6,7:1) y «Top 10 %» en dorado (`amber-9` de fondo, `amber-12` de texto, ~7,2:1);
  las dos pasan AA en 12 px. El fondo es opaco, así que la foto no cambia el contraste. La
  vista les pone la clase `light` de Radix, que fija las escalas en sus valores claros: la
  pastilla se ve igual en tema claro y oscuro (en oscuro, el paso 7 sería otra pastilla
  oscura y el paso 12, texto claro). Antes eran pastillas oscuras con texto blanco y el
  color solo en el ícono. La portada es un botón con
  `aria-label`, que tapa lo que lleva pintado; por eso su nombre accesible (`cover_label`)
  dice también las insignias: «Ver el reel aquí. En ascenso: 2,4 veces las vistas que suele
  tener esta cuenta. Top 10 % de tu rubro.».
- **«Top 10 % de tu rubro»:** va debajo de la primera y se explica (revisión de UX,
  2026-11-30): en «Detalles», la fila «Frente a tu rubro: Entre el 10 % con más vistas de los
  últimos 90 días», solo si el reel tiene la insignia, con las cifras tomadas de
  `TOP_PERCENTILE` y `TOP_WINDOW_DAYS`; el mismo texto es el `title` de la pastilla. `brand_rubros` sale de
  `brand_niche`: la clave del Brand Kit (`connect.sector`) o nada. Si la marca solo tiene
  `rubro_text` o no tiene rubro, el conjunto queda vacío y no aparece ninguna «Top 10 %»;
  nunca se compara contra «todos los rubros».
- **Distribución sobre la imagen:** las insignias se apilan una por línea arriba a la izquierda,
  sin cortes de línea (`nowrap`; la más ancha, «En ascenso · x1250 vistas», mide ~12 rem
  con el ícono, y las insignias tienen ~13,9 rem en una tarjeta que nunca baja de 16 rem).
  Una al lado de la otra no caben. La red («TikTok») pasa de arriba a la derecha a la línea de
  abajo, a la izquierda de la duración, para que arriba no quede una fila partida con un
  elemento suelto. Arriba va lo que hace destacar al reel; abajo, qué es.
- **Mientras el reel se reproduce (Deivid, 2026-11-30):** el reproductor reemplaza a la
  portada. Cuándo cambian de sitio las insignias lo decide el mismo `playing_key` que cambia
  la portada por el reproductor, y dónde van lo decide la misma condición que elige entre
  nuestro `<video>` y el `iframe` de la red (`embed_only`: el video falló o el reel no trae
  MP4), sin estado nuevo:
  - **nuestro `<video>`** (el MP4 que la tarjeta reproduce en la app, sin el encabezado de
    la red y con los controles abajo): las insignias se quedan arriba a la izquierda, encima
    del video, como en la portada; el botón de cerrar va arriba a la derecha. Sin línea de
    abajo;
  - **el `iframe` de TikTok o Instagram** (respaldo): encima no va nada, porque taparía el
    encabezado de TikTok; las insignias bajan a una línea debajo del video, primero las
    pastillas y después «TikTok · 130 s» (`reels_badges_view.playing_line`).
  Al cerrar el video, vuelven arriba a la izquierda de la portada. Las pastillas son un grupo que
  baja entero: si no caben junto a la red, pasan juntas a la línea siguiente, y si no caben
  una al lado de la otra (a 375 px o en una tarjeta de 16 rem), se apilan como en la
  portada. Nunca se cortan: con letra grande se oculta la cifra, igual que arriba.
- Nunca falla: si no se pueden leer las insignias, la tarjeta sale sin insignias y sin cifra.
  Sin migración, sin llamadas pagadas, sin escrituras. Solo se miden los reels que se muestran,
  con una sola lectura por carga para las dos listas (una del Brand Kit y hasta tres consultas).

**RF-10 «Comparar cuentas» (2026-11-30, m-25119468, rama `feat/m-25119468-comparar-cuentas`
sobre RF-07a; diseño de Deivid del 2026-11-30).** Sin migración y sin llamadas pagadas.

- **Entrada, sin botón nuevo en la barra.** En el filtro «Cuenta» (popover en escritorio,
  sección de la hoja «Filtros» en el teléfono), debajo de la lista: «Elige entre 2 y 3
  cuentas para compararlas.» y «Comparar cuentas». Con 0–1 o 4+ marcadas el botón queda en
  `q-button-off` con `aria-disabled` y la línea dice por qué («Marcaste 1. Elige 1 más…»,
  «Marcaste 4. Quita 1…»). Atajo: con 2–3 en «Cuenta», sobre la lista, el panel suave
  «Estás viendo N cuentas.» con el mismo botón.
- **Vista.** Reemplaza la lista, como la de cuentas nuevas de RF-07a: panel suave con el
  título, «Con sus últimos reels guardados. Marcamos el mejor en las cifras que se pueden
  comparar; tú decides qué pesa más para tu negocio.» y «Volver a los reels». Cualquier control de la barra la
  cierra (`_start_refilter`, «Buscar reels nuevos», «Listo» de «Descubrir cuentas nuevas»).
  Dirección propia `?comparar=red:handle,…` (más `modo=ideas` y, en competidores,
  `lado=competidores`): abrir agrega un paso al historial, así el «atrás» del teléfono
  vuelve a la lista; la ✕ (solo con 3, «Quitar a @x de la comparación») reescribe el mismo
  paso. Al recargar, `load` lee `?comparar=` y la vuelve a abrir.
- **Datos (`creators/account_compare.py`).** Cada cuenta con SUS últimos 12 reels medibles
  de `public_reels` (cm-1: vistas > 0, sin conteos ocultos, ≥ 3 días al leerse), no con el
  N más chico de las otras; bajo el nombre «con N reels» si son menos de 12, «Pocos reels
  guardados: N» si son menos de 3. Las cifras de cm-1 salen de `metrics.compare()` llamada
  con una cuenta a la vez (no se usa `service.compare_creators`, que exige lecturas
  pagadas, ni hay botón «Actualizar»). Seguidores de `creators.followers`.
- **Cifras, en orden:** vistas por video (mediana), reels que encajan con tus productos
  («4 de 12», el veredicto más nuevo de la marca por reel en `brand_reel_verdicts`, por
  `tenant_session`; con menos de 3 revisados, «Sin dato»), reels en ascenso (≥ 2× su
  mediana), llega a gente que no la sigue (mediana ÷ seguidores), interacción (mediana de
  (reacciones + comentarios) ÷ vistas), qué tan seguido publica (reels dentro de
  `reel_accounts.covered_days` hasta su última lectura completa, por semana), duración que
  mejor le funciona (los 4 tramos del filtro, con ≥ 3 reels), seguidores, su mejor reel (la
  portada se reproduce en su lugar, con «N vistas») y «Top 10 % de tu rubro» (insignia de
  RF-09 sobre sus reels; oculta mientras todas estén en «Sin dato»). «🏆 Mejor» —palabra y
  cifra en negrita— solo en las cinco primeras; «Sin dato» nunca cuenta como 0; sin
  puntaje total. Al pie, «Datos de: @a hoy · @b hace N días».
- **Teléfono y escritorio.** Contenedor `.q-compare` con *container query*: por debajo de
  640 px de ancho de la vista, una tarjeta por cifra con las cuentas en filas (el @ se corta
  en «.» o «_», cifra y «Mejor» en una sola unidad); desde 640 px, la tabla `rx.table`
  surface de m-24946132.
- **Cierre de cada cuenta.** Competidor: «Revisarla cada lunes» (el mismo `toggle_weekly` de
  «Tus competidores»); con 6 ya marcadas, la línea del límite y «Cambiar competidores»;
  marcada, «Se revisa cada lunes» (pulsarla la desmarca). Inspiración: «Ver sus reels»
  («Cuenta» = esa cuenta, gratis).
- **Datos de prueba (`qualify_rf05_live`, nibbles burger, 2026-11-30):** los 8 competidores
  no tienen ningún reel en `public_reels` → «Pocos reels guardados: 0» y todo en «Sin dato»
  salvo seguidores. Ninguna cuenta de `creators` tiene rubro → «Top 10 % de tu rubro»
  siempre oculta. En inspiraciones, «encajan con tus productos» queda en «Sin dato» para
  joeburgerchallenge, samys.sc, thezachchoi y upbeateats (menos de 3 reels revisados), y
  «duración» para smash_hiro; 365sanguchez no tiene reels guardados.
- **Revisiones.** Código: el «atrás» sobre `?comparar=` volvía a correr el `on_load` de
  `/create` y remontaba las ideas (se perdía el lado); `CreativeState._ideas_history_warm`
  lo trata como paso tibio, como hizo ED-04 con el editor. UX: con una cuenta sin reels la
  nota dice «Aún no tenemos reels suyos», y si ninguna tiene 3 un aviso dice qué hacer
  («Las que se revisan cada lunes tendrán sus cifras aquí después del lunes.»); los nombres
  accesibles empiezan con las palabras visibles.
- **Decidido por Deivid (2026-11-30, revisión en vivo, aprobada):** la frase de arriba pasa
  a «…Marcamos el mejor en las cifras que se pueden comparar…», porque «Mejor» solo va en
  las cinco primeras; y «Qué tan seguido publica» sigue en «Sin dato» cuando la lectura
  completa de la cuenta no tiene reels.

Descartadas: RF-06 «Competencia del sector» (decisión 1), RF-08 «Buscar por producto»
(decisión 2), RF-03 (fusionada en RF-01).

## Costo (extra por marca y mes, sobre los ~USD 0,55 de hoy)

Precios: crédito ScrapeCreators USD 0,0019 (`pricing_data/v10.json`); veredicto de Claude
USD 0,00098/reel (R17); tope por negocio 150/día, 600/mes. Estimaciones [S]; confirmar con una
semana de R17 tras cada historia.

| Opción | Más reels (RF-01) | Región/rubro (RF-04) | Competidores (RF-05) | Cuentas nuevas (RF-07b) | Extra/mes |
|---|---|---|---|---|---|
| A. Completa | Ficha para todos | Perfil + Claude | 12 cuentas, recorrido completo | 1/semana, tope común | ≈ USD 2,4 |
| **B. Recomendada** | Ficha solo para las 8 ideas | Gratis primero, Claude de respaldo | 6 cuentas, recorrido completo | Base compartida primero, presupuesto 50/200 | **≈ USD 0,6–0,8** |
| C. Mínima | Ficha solo para las 8 ideas | Solo gratis | 6 cuentas, página 1, sin transcripción | Sin pagar | ≈ USD 0,15 |

Todas son puertas de dos vías (constantes y presupuestos). Medición: `vendor_usage_events`
(`reels_list`, `reels_transcript`, `profile`, `referentes_search`), `brand_reel_runs.cost_usd`
y Langfuse.

### RF-07b: búsqueda pagada de cuentas nuevas

Decisión de Deivid (2026-11-25, opción 1): el presupuesto propio de la búsqueda (50 créditos
al día y 200 al mes por negocio, en su zona horaria) cuenta **dentro** del tope general del
negocio (150/600). La puerta medida reserva cada crédito en ese tope antes de llamar. Se mide
con su propia feature, `discover_accounts_search` (migración 0185), para leerla aparte de
las demás. Por eso un día de muchas búsquedas puede dejar menos cupo para la corrida
semanal de ideas de los lunes. Es una puerta de dos vías: sacar la feature del tope general
es un cambio de código, sin migración. Cada búsqueda cuesta 1 crédito (≈ USD 0,0019), 2 como
máximo, y repetirla en la misma semana cuesta 0 porque la respuesta queda en
`vendor_payloads`. Código: `qualify_api.creators.discover_paid`.

**Pantalla (2026-11-26; desde el 2026-11-27, debajo de las tarjetas de cuentas nuevas).** Solo con menos de 8 cuentas: «Encontramos
pocas cuentas. ¿Quieres que busquemos más en TikTok?» y el botón «Buscar más cuentas en TikTok»,
a todo el ancho (sin ninguna cuenta, la pregunta es «¿Quieres que busquemos en TikTok?»). No aparece, y en su lugar va la frase, cuando el filtro Canal es Instagram («Por
ahora la búsqueda de cuentas nuevas solo funciona en TikTok.»), cuando el presupuesto propio ya se
gastó («Hoy ya se alcanzó el límite de búsquedas de tu negocio. Inténtalo mañana.» o el mensual;
se lee gratis al abrir) o cuando no hay rubro para buscar («Para buscar en TikTok, primero elige el
rubro de tu negocio en tu identidad de marca.»). La búsqueda usa siempre el rubro, la ciudad y
el país del negocio (Deivid, 2026-11-27); lo que trae queda dentro de «Locales». Se paga solo al pulsar el botón, con el id del dueño. Mientras busca, el botón dice
«Buscando…» (`aria-busy`); no se puede pulsar mientras se leen o se traen las cuentas.
Después se dice el resultado en la región `role="status"` de la vista: «Sumamos N cuentas
nuevas de TikTok a la lista.», que ninguna coincide con los filtros, que no se encontró nada o
«No pudimos buscar cuentas nuevas en este momento. Inténtalo más tarde.». Si sumó cuentas, la
vista se relee y trae sus reels como al tocar «Listo» (hasta 12 cuentas, una sola vez cada una);
la oferta lo avisa: «Si encontramos cuentas, también traemos sus reels: hasta 12 lecturas más de
tu mes.». Si el dueño sigue una cuenta mientras se traen, su lectura ya no se paga.
Las cuentas encontradas solo entran a la vista: seguirlas sigue siendo el clic del dueño. Pruebas sin red: `httpx.MockTransport` detrás de la puerta medida real.

## Restricciones y cuidados

- Toda lectura pagada pasa por `referentes/reel_runs.py` y `reel_schedule.py`. ScrapeCreators con
  `just sc`. Nada pagado sin OK de Deivid escrito en la sesión.
- Analizador de reels activo en producción (`QUALIFY_REEL_ANALYSIS_DESCRIBE=1`): solo sobre ideas.
- Migraciones: main en 0181, siguiente libre 0182 (avisar a «creacion de tickets» al reservarla).
  `creators` y `public_reels` son globales (dato público); `brand_*` con `tenant_session` y RLS.
- Procedencia en región/rubro inferidos e insignias. Asistido: «Seguir como…» lo pulsa el dueño.
- Un PR por ticket; review-agent + ux-designer antes de cada PR; merge con `just merge` por
  «creacion de tickets».

## Evidencia

- Pedido y decisiones de Deivid, 2026-11-25 (captura de Top Ads).
- m-24872324 (Herwin, 26/10); épica m-24854843 «Ideas para tus reels» (ADR 42).
- Código: `Qualify/discover_reels.py`, `packages/api/src/qualify_api/referentes/`
  (`reels.py:59-62,106-135`, `reel_runs.py:163,1129`), `Qualify/creative_wizard_pages.py:3667`,
  migraciones 0020, 0036, 0117, 0125.
- `docs/adr-42-ideas-reels-costo.md`, `docs/descubrir-reels-scrapecreators.md` (R17).
