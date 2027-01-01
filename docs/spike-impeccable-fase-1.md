# Impeccable en el sistema visual de la marca: fase 1 (análisis)

2026-12-30 · Sin cambios de producto. Repo analizado: `pbakaus/impeccable` (`98b3a9d`, motor 0.1.57).
Motor probado: 0.1.56, el que ya estaba instalado.

## Veredicto

- **Detector: no conviene meterlo al producto.** En los estilos de biblioteca (v2 en adelante),
  `render_gate.py` ya revisa contraste sobre foto, solapes, letras cortadas, zona segura y tamaño
  mínimo de texto, con umbrales más exigentes.
- **Prompts: sí aportan.** No encontré nada en Qualify que juzgue si una pieza se ve bien o si se
  distingue de la de otro negocio.
- **Hueco encontrado:** los estilos portados a mano (`library_version=None`) y la biblioteca v1 no
  pasan por las reglas de composición: solo se revisa que salga el precio y que el texto no se
  encoja de más (`check_render`).

## Prueba del detector sobre Remotion

Pieza `brand_still` con datos de prueba del repo, con un defecto puesto a propósito cada vez. La
columna del detector es la ruta que funciona dentro del Chrome de Remotion. La última columna sale
de leer el código, **no** la probé con los mismos defectos.

| Defecto | Detector | Compuerta actual (biblioteca v2+) |
|---|---|---|
| Texto gris sobre fondo liso | lo encuentra | el validador revisa los pares de color del estilo |
| Texto crema sobre foto clara (~1,8:1) | lo encuentra | contraste en el peor caso: 4,5 y 3,0 |
| Texto gris sobre foto clara (2,0 a 2,5:1) | **no lo encuentra** | igual que arriba |
| Titular que se sale | lo encuentra | letras cortadas y escala mínima |
| Texto encima de texto | lo encuentra | solapes |
| Texto de 14 px en lienzo de 1080 | **no lo encuentra** | mínimo de 30 px |
| Texto de 9 px | lo encuentra | mínimo de 30 px |
| Degradado en las letras | lo encuentra | no lo revisa (es gusto) |

- Sobre las piezas **sin** defectos dio entre 3 y 8 hallazgos por pieza, todos falsos para una
  pieza de redes: sombra dura, mayúsculas en la cinta, resplandor, rayas de fondo.
- Simulando el ancho de un teléfono (390 px) sí encuentra los 14 px, pero además marca tres
  etiquetas de 22 a 28 px de la pieza limpia.
- Sobre un archivo HTML suelto no sirve: compara el texto contra el fondo equivocado.
- Para usarlo en producción habría que retener el render (cambio en `packages/render`) y meter su
  binario de Linux en el contenedor, que es una dependencia nueva.

## Reglas del detector (63)

**Sirven tal cual (6):** `low-contrast`, `text-overflow`, `text-occlusion`,
`clipped-overflow-container`, `broken-image`, `buried-raster`. Las tres primeras, probadas.

**Sirven adaptadas, con umbral propio para redes (17):** `tiny-text`, `undersized-ui-text`,
`tight-leading`, `line-length`, `wide-tracking`, `extreme-negative-tracking`, `all-caps-body`,
`cramped-padding`, `gray-on-color`, `flat-type-hierarchy`, `straggler`, `unbalanced-heading`,
`justified-text`, `design-system-font`, `design-system-color`, `design-system-radius`,
`design-system-font-size`.

**No aplican (40):**

- *Comportamiento o estructura web:* `nested-cards`, `monotonous-spacing`, `bounce-easing`,
  `pulsing-dot`, `blinking-cursor`, `marquee`, `hover-layout-shift`, `content-hidden-at-rest`,
  `edge-flush-cards`, `first-viewport-column-overflow`, `body-text-viewport-edge`,
  `skipped-heading`, `heading-rhythm`, `script-error`, `repeated-container-text`, `oversized-h1`.
- *Gusto, que choca con decisiones de la marca:* `side-tab`, `border-accent-on-rounded`,
  `overused-font`, `gradient-text`, `ai-color-palette`, `cream-palette`, `hard-offset-shadow`,
  `dark-glow`, `radial-halo`, `radial-spotlight-glow`, `repeating-stripes-gradient`,
  `codex-grid-background`, `gpt-thin-border-wide-shadow`, `icon-tile-stack`,
  `italic-serif-display`, `hero-eyebrow-chip`, `kicker-above-heading`, `numbered-section-labels`,
  `organic-clip-path`, `shape-assembled-illustration`.
- *Redacción de páginas de software:* `em-dash-overuse`, `marketing-buzzword`,
  `aphoristic-cadence`, `theater-slop-phrase`.

## Prompts (`skill/reference/`)

| Grupo | Archivos | Qué tomar |
|---|---|---|
| Criterios válidos para una imagen | `craft-floor.md` (parte «Verify»), `layout.md`, `typeset.md`, `colorize.md` | Contraste, jerarquía, agrupación, ritmo del espacio, color con intención |
| Adaptar: cómo calificar | `critique.md`, `critique-rubric.md` | Severidad P0 a P3; cada falla con lugar y arreglo; la prueba «¿otro negocio podría usar esta pieza sin cambiar nada?» |
| Adaptar: avisos, no rechazos | `craft-floor.md` (parte «Refuse») | Rasgos de «hecho por IA»; la marca manda sobre la lista |
| Adaptar: para regenerar | `distill.md`, `quieter.md`, `bolder.md`, `polish.md`, `delight.md`, `clarify.md` | Vocabulario de correcciones |
| Adaptar: para generar mejor | `shape.md`, `new-work-world.md` | Cómo definir el mundo visual de una marca antes de pedirle el estilo a Opus |
| No aplica | `adapt*`, `audit*`, `animate`, `optimize`, `harden`, `onboard`, `ios`, `android`, `generate`, `live*`, `hooks`, `doctor`, `init`, `document`, `extract` | Son de web, de apps o de comandos |

**Licencia:** Apache 2.0. Si copiamos o adaptamos texto hay que conservar la licencia y los avisos,
e indicar lo que cambiamos. La parte MIT (`ios.md`, `android.md`) no la usamos.

## Lo que esto deja para la fase 2

1. Un crítico con visión sobre el PNG, con la rúbrica adaptada: es lo que cubre lo que hoy no se
   juzga.
2. Llevar las reglas de composición que ya tenemos a los estilos que hoy no las pasan.
3. El detector, descartado salvo que aparezca un caso que las dos anteriores no cubran.

## Sin verificar

- Solo `brand_still`, y los defectos solo en la pieza de producto; sin fotos reales ni video.
- Las piezas diarias (`layer_still`): no revisé qué compuerta tienen.
- Solo macOS con Chrome 159, no el contenedor de Linux.
- El tipo de evidencia que usa cada regla se clasificó por el archivo que la emite, no leyendo
  cada una.
