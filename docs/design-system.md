# Qualify — UX/UI y Design System

`[v3 — 2026-10-08]` · Aplica a la app Reflex en `Qualify/` · Código: `Qualify/ui/` (`tokens.py`, `layout.py`, `primitives.py`), `assets/qualify.css` (+ una hoja por dominio: `qualify-planner.css`, `qualify-brand.css`, `qualify-publish.css`, `qualify-inbox.css`), `assets/glass-nav.js`, `rxconfig.py`, `Qualify/test_design_system_guard.py` · Guía viva: ruta `/design` · Plan de la migración: `docs/plan-migracion-liquid-glass.md`

> **Regla de la casa:** el sistema vive en el código, no en este documento. Este doc explica *por qué* y *cuándo*; `Qualify/ui/` dice *cómo*, `/design` lo demuestra renderizado con el tema real y `test_design_system_guard.py` lo hace cumplir en CI. Si algo aquí contradice a `Qualify/ui/` o a `assets/qualify.css`, gana el código y hay que corregir el doc. Todo componente nuevo de `Qualify/ui/` se muestra en `/design` en el mismo PR; `test_design_system_guard.py` lo exige.

> **v3 (2026-10-08):** el sistema adopta el **material** del kit Liquid Glass (LiquidOS Studio 3.0) conservando nuestra paleta, nuestra tipografía y nuestras primitivas. Lo que cambia está en §3.4 (material y diales), §4.2 (el menú de vidrio), §5 (skin de Radix, regla de espera), §9 (guard, hojas por dominio) y §10.8–10.17 (decisiones D1–D14 del plan). Lo que no se menciona sigue igual que en v2.

> **Cambio de regla (fundador, 2026-12-31):** «Cambio la regla. Los componentes del kit se integran en Qualify/ui/. Sigue sin valer inventar componentes que no estén en el kit ni en nuestras pantallas.» Reemplaza a «no se crean componentes nuevos» (2026-10-08). Detalle en §9.1; el catálogo de qué está listo, pendiente o descartado es la skill `qualify-ui`.

---

## 0. Qué es esto y para quién

Qualify es la consola con la que el operador de uno o varios negocios locales (cafetería, agencia de viajes, inmobiliaria, microcentro comercial — Cúcuta/Táchira hoy) **escucha** lo que se dice de su negocio en redes y **actúa**: conecta cuentas, publica, elige qué contenido monitorear, revisa leads, lee la salud de su web. Un login puede tener uno o varios negocios, se trabaja en uno a la vez y se cambia con «Cambiar de negocio» ([ADR 43](adr-43-un-login-varios-negocios.md), firmado el 2026-10-25). El operador está ocupado, entra entre tareas, casi siempre en laptop y a veces en el móvil.

De ahí las tres preguntas que toda pantalla debe responder, en este orden y sin scroll:

1. **¿En qué negocio estoy?** (el logo y el nombre del negocio encabezan el sidebar; debajo, «Con el respaldo de ◎ Qualify» enlaza al landing; en el teléfono, donde el sidebar es el cajón «Más», una etiqueta «Estás en {negocio}» sobre el título)
2. **¿Qué pasa?** (cifras, estados, señales)
3. **¿Qué hago ahora?** (una acción principal por pantalla)

**La premisa Liquid Glass (fundador, 2026-10-08).** El kit comprado (`reference/liquid-glass/`, vendorizado, no se edita) aporta **el material**: vidrio con refracción, relieve translúcido, brillo en el borde, su movimiento. Todo lo demás es nuestro y no se negocia: la **paleta** (acento teal, gris slate, tonos grass/amber/tomato — `rxconfig.py` sigue siendo el único sitio donde se cambia un color), la **tipografía** (IBM Plex Sans + Plex Mono, no la Inter del kit), las **primitivas** (`Qualify/ui/`) y el comportamiento (Radix). El tema arranca **en oscuro** (`appearance="dark"`), porque el material se definió en el Glass Lab del kit, que es dark-first; el claro sigue a un toggle de distancia con su propio material. Y una regla operativa: lo que una pantalla ya usa sin regla se trae al sistema (eso es migrar) y **no se inventan componentes** que no estén en el kit ni en nuestras pantallas. Desde el 2026-12-31 los componentes del kit sí se integran en `Qualify/ui/`, por lotes que aprueba el fundador (antes: «no se crean componentes nuevos»; la regla vigente está en §9.1).

Este documento cubre: principios (§1), auditoría (§2), fundamentos/tokens y material (§3), layout (§4), componentes (§5), patrones (§6), escritura UX (§7), accesibilidad (§8), cómo extender (§9), decisiones con su justificación (§10) y el rediseño por paneles con vidrio (§11, propuesta).

---

## 1. Principios

| # | Principio | Qué significa en la práctica |
|---|---|---|
| P1 | **Estado = color + icono/punto + palabra** | Nunca color solo. Sentimiento, salud de conexión, intento de publicación, sync: siempre `signal_pill`/`tone_badge` con la palabra escrita. El caso de tres estados ("desconocido") es la razón: color-solo lee como un "no" suave. |
| P2 | **La variante codifica la categoría** | Badge `soft` = estado · `outline` = identidad (plataforma, entidad) · `surface` = etiqueta/categoría · `solid` = solo la acción principal (botones). Ver §5.3. |
| P3 | **Una acción principal por pantalla** | Un solo botón `solid`; lo demás `soft`/`outline`/`ghost`. Si hay dos "principales", falta decidir. |
| P4 | **Islas flotantes, material por rol** | Toda superficie flota sobre el suelo de la app con la elevación de reposo (`T.ELEV_ISLAND`). Los grupos se separan por **aire**, no por líneas. El material depende del rol (§3.4): *island* = vidrio con blur, *card* = relieve translúcido sin blur, *control* = relieve. Y la elevación **significa** «esto responde»: sólo sube al hover lo que hace algo al pulsarlo (`card(interactive=True)`). |
| P5 | **Vacío y error dirigen** | Un estado vacío es una invitación a actuar (hecho + siguiente paso). Un error dice qué pasó y cómo se arregla; no se disculpa ni es vago. |
| P6 | **Cifras e identificadores tienen su tipografía** | Números tabulares (`q-nums`) en tablas y stat cards; `@handles`, ids y timestamps en mono (`q-mono`). El producto es señales y métricas; que se lean como tales. |
| P7 | **Tokens por rol, nunca por valor** | Una pantalla pide `T.TEXT_MUTED`, `tone="error"`, `T.PAGE_X`; no pide `"tomato"`, `"#0f172a"` ni `"2rem"`. Así el sistema se mueve una vez y en todos lados. Desde v3 lo comprueba un test (§9.1). |
| P8 | **Dos curvas, tres duraciones** | Muelle (`T.SPRING`) para lo que cambia de tamaño o de forma; ease (`T.EASE`) para color, opacidad y máscara. Desde v3 las dos curvas son las del kit (§3.4). Si un movimiento pide otra curva, es que no encaja en el sistema. |
| P9 | **Español, tú, sentence case** | La UI habla al operador de tú, en español latino neutro, con verbos concretos. Ver §7. |
| P10 | **El material es del kit; la paleta es nuestra** | Vidrio, relieve, brillo y curvas vienen de `liquidos.css` a través del puente `--lq-*` (§3.4). Ningún color del kit entra: cada tinte es una variable Radix. Un color escrito a mano es un fallo del guard. |
| P11 | **Skeleton = carga de contenido; spinner = trabajo en curso** | Lo que se está *leyendo* y va a aparecer se espera con la forma de lo que viene (`skeleton_*`); lo que se está *haciendo* (scraping, generar, publicar) se espera con un anillo junto a la frase que lo dice (`loading_spinner`). Siempre, sin excepciones; el guard prohíbe `rx.skeleton`/`rx.spinner` en páginas (§5.4). |

---

## 2. Auditoría del estado previo (2026-08-18) y qué cambió

Se revisaron los 8 módulos de página + `components.py` antes de tocar nada. Tras el merge de `main` (PR #15, motor de contenido) se migraron también las 4 rutas de `creative_pages.py` (`/brand`, `/create`, `/drafts`, `/drafts/[draft_id]`): su `_screen`/`_padded`/`_card`/`_error_callout` locales son ahora envolturas finas sobre `app_shell`/`page_body`/`card`/`callout`, y sus tres entradas de nav viven en `ui.NAV_ITEMS`. El acordeón de rutas de imagen (orden por `rank`, rutas bloqueadas visibles + deshabilitadas, `GENERATE` última con «NO RECOMENDADA») se conservó tal cual: es semántica de producto, no estilo.

| Hallazgo | Evidencia | Resolución |
|---|---|---|
| Shell duplicado 7 veces (8 con `creative_pages._screen`) | Cada `*_index()` repetía `rx.hstack(sidebar(), rx.vstack(topbar…))`; cada página tenía su `_topbar()` con la misma estructura y `padding="1.5rem 2rem 1rem 2rem"` (6×) | `ui.app_shell` + `ui.page_header` + `ui.page_body`. Las 8 páginas migradas. |
| Gutter hardcodeado | `padding="0 2rem 2rem 2rem"` ×14 y variantes; sin respuesta a móvil | Token CSS `--q-page-x` (2rem / 1rem < 900px), expuesto como `T.PAGE_X`. |
| Receta de tarjeta repetida | `_CARD` dict en vitrina; el mismo trío borde/radio/fondo inline en components, connections, inbox, auth | `ui.card` + tokens `BORDER`/`RADIUS_CARD`/`SURFACE_BG`. |
| 47 usos de `rx.color("gray", 10)` y 13 de `gray 8` sin nombre de rol | grep sobre `Qualify/*.py` | `T.TEXT_MUTED` / `T.TEXT_FAINT`, con la regla de que `FAINT` no es para texto que deba leerse. |
| Colisión de acento | Acento `violet`; TikTok `purple`; interés de lead `violet`; el acento se confundía con identidad y con etiqueta | Acento `teal` (§10.1); TikTok sigue `purple` pero ahora es distinguible; etiqueta → `tag()` gris `surface`. |
| `orange` para "TEMPORAL" y `amber` para "demo"/warning conviven | inbox `_sync_section` vs vitrina `_disclaimer` | Un solo tono `warn` (`amber`). `demo_notice` para el patrón "banda punteada". |
| Empty states y skeletons re-escritos 5 veces | connections, leads, clarity, inbox (×2) | `ui.empty_state`, `ui.skeleton_card`, `ui.skeleton_rows`. |
| Callouts de error con `rx.box(padding=…)` alrededor | connections, leads, inbox, publishing, clarity | `ui.callout(msg, "error"|"warn"|…)` dentro de `page_body`, sin wrapper. |
| Sin fuente definida (system-ui) | `rx.App()` sin `stylesheets`, tema sin `gray_color` | Plex Sans/Mono vía `assets/qualify.css`; `gray_color="slate"`. |
| Sin foco visible propio, sin `prefers-reduced-motion` | — | Ambos en `assets/qualify.css`. |
| Buenas prácticas ya presentes que se conservan | "estado nunca color-solo" en connections y vitrina; toggle de modo oscuro en toda página; copy en tú | Formalizadas como P1, §4.2 y §7. |

Lo que **no** se tocó a propósito: la lógica de estados, los VMs/providers y los tests puros; los internos de vitrina/clarity más allá del shell y los tokens.

### 2.1 Inventario previo a la migración Liquid Glass (2026-10-08)

Medido en `docs/plan-migracion-liquid-glass.md` §2 y resumido aquí porque explica el alcance de v3: 22 primitivas propias con uso real en páginas (`callout` 93, `card` 72, `tone_badge` 27, `page_header` 19…), pero **Radix llamado directo desde páginas en volumen** (`rx.button` 184, `rx.table` 92, `rx.select` 70, `rx.toast` 50, `rx.input` 48, `rx.badge` 48, `rx.segmented_control` 34…) y **estilo inline fuera del sistema** concentrado en el creativo (`creative_wizard_pages` 60 usos + 32 colores hex, `planner_page` 40…; `vitrina_page`, con 18, se retiró en m-24848515). La respuesta de v3 no es envolver esos 184 botones en una primitiva nueva: es un **skin global de Radix** (§5) que les da el material sin tocar su API, más un **guard** (§9.1) que impide que vuelvan los hex y los `rx.color(` sueltos, lote a lote.

---

## 3. Fundamentos (tokens)

Fuente de verdad: `Qualify/ui/tokens.py` (Python) + `assets/qualify.css` (CSS: tokens `--q-*`, puente `--lq-*`, diales `--q-lab-*`). Radix Themes provee las escalas; el kit provee el material; Qualify decide el rol.

### 3.1 Color

**Base (fijada una vez en `rxconfig.py`):** `appearance="dark"` (por defecto oscuro desde 2026-10-08, §10.10), `accent_color="teal"`, `gray_color="slate"`, `radius="medium"`, `scaling="100%"`, `panel_background="solid"`. Modo claro/oscuro: Radix, con toggle en cada header.

**Cómo se lee una escala Radix (1-12), y qué paso usar para qué:**

| Pasos | Rol | Ejemplo Qualify |
|---|---|---|
| 1-2 | Fondos de app / de superficie | panel de página = `--color-panel-solid` (opaco); el suelo (`T.GROUND`) y la tarjeta ya no son pasos planos sino material (§3.4) |
| 3-5 | Superficies interactivas (hover/activo) | lavado de zona del sidebar = `accent-a3`/`iris-a3`; hover de fila de tabla = `gray-a2`; fallback plano del nav activo = `accent-a4` (decidido el 2026-12-27: el color de la opción activa cambia, §10.20-2) |
| 6-8 | Bordes y separadores | borde = gray-5 (`BORDER`), fuerte = gray-7, foco = `--q-focus-ring` (accent-11, §8), línea de zona = `accent-a6` |
| 9-10 | Sólidos (punto de estado, cifra; lo relleno con letra usa 11 en claro y 8 en oscuro, §10.20-1) | `status_dot` = tono-9; cifra de stat (`T.figure_color`): roja y azul en paso 11; gris en paso 12; acento y verde en 12 en claro y 11 en oscuro; ámbar en 12 en claro y 10 en oscuro; tinte del material = `accent-9` |
| 11-12 | Texto | texto normal = gray-12; secundario = gray-11 (`TEXT_MUTED`); nav activo = gray-12 (§10.20-2); verde, ámbar, azul, cian y naranja como texto en el tema claro = paso 12 (§10.20-6) |

**Tonos semánticos** (`T.TONE_SCALE`, se piden por rol):

| Tono | Escala | Significa | Ejemplos |
|---|---|---|---|
| `accent` | teal | acción principal, marca, "lo que importa" | botón principal, total de menciones |
| `ok` | grass | sano, positivo, entregado | conexión activa, sentimiento positivo, publicado |
| `warn` | amber | atención, degradado, temporal/demo | conexión degradada, "por verificar", banda demo |
| `error` | tomato | fallo, revocado, negativo | error de carga, conexión revocada, sentimiento negativo |
| `info` | blue | informativo, en curso | avisos de cuota, "sincronizando" |
| `neutral` | gray | desconocido, pendiente, neutro | sentimiento neutro, estado no mapeado |

Regla de degradación: un tono no mapeado cae en `neutral`, nunca en `accent` ni en alarma (`tone_scale` lo garantiza). El puente del kit respeta el mapa: `--lq-success`/`--lq-warning`/`--lq-danger` **son** `grass-9`/`amber-9`/`tomato-9` (§3.4).

**Identidad de plataforma** (`T.PLATFORM_SCALE`, siempre badge `outline`): Instagram `pink` · TikTok `purple` · Facebook `blue` · WhatsApp `green`. Son identidades, no estados: por eso nunca `soft` y nunca sin la palabra.

**Rol «hecho con IA»** (`T.AI_SCALE`, tokens `--q-ai-*`; m-25026602): lo que hace la IA en la
línea de tiempo usa la escala **iris**, la misma del lavado de la zona «Publica». Es un rol, no
un estado (el estado conserva su tono) y nunca va solo: siempre con el ✦ y una palabra. Detalle
en §5.10.1.

**Contraste:** texto solo en pasos 11-12 sobre fondos 1-3 (Radix garantiza ≥ 4.5:1); el secundario es el paso 11 (`TEXT_MUTED`). **Verde y ámbar en claro:** el paso 11 solo llega a 4,56 y 4,61:1 sobre blanco puro y baja de 4,5:1 sobre cualquier fondo gris o de su propio tono; por eso el texto pasa al 12 (§10.20-6). **Azul** hace lo mismo (4,25:1 sobre su a3), y **cian** y **naranja** como tinta de identidad (4,26 y 3,99:1). Lo hace `assets/qualify.css` en un solo sitio: `--<escala>-ink` (claro 12, oscuro 11) para teal, grass, green, amber, blue, cyan y orange, y `--accent-11`/`-a11` apuntan a él en las escalas de componente (todas menos cyan y orange); enlaces, botones, insignias, avisos y `T.tone_color(…, 11)` lo siguen. Para texto nuevo se escribe `var(--<escala>-ink)`, nunca `var(--<escala>-11)`. El paso 11 se queda en los iconos de aviso y de estado (les basta 3:1), los rellenos (`--q-accent-11`) y todo el tema oscuro. En claro, los iconos que heredan `currentColor` en botones, enlaces e insignias siguen al texto al paso 12; en el 11 quedan los iconos de aviso y de estado. **Enlaces en claro:** el paso 12 ya no distingue un enlace del texto solo por el color, así que los enlaces de texto van subrayados (igual que `underline="always"`: color suave de la escala). No llevan subrayado los que envuelven una tarjeta, imagen, fila con icono o botón, ni los de navegación (`underline="none"`); un botón `ghost` que se lee como enlace usa `.q-underline-light`. En oscuro no cambia nada. Lo vigila `Qualify/test_ink_contrast_guard.py`. `TEXT_FAINT` (gray-8) es para iconos decorativos, **no** para texto que deba leerse. Los placeholders van en `--gray-a11` (lo hace `qualify.css`; los campos deshabilitados quedan como en Radix). **Rojo (tomato y red) en claro:** el texto se queda en el 11 (el 12 se ve marrón, como el ámbar) y el fondo suave de insignias, botones y avisos `soft` baja a a2; el botón marca el paso del puntero con una línea, no con un fondo más oscuro. **Blanco sobre «Por probar» / «Ya probada»:** todas las paradas del degradado son paso 11 en claro y 8 en oscuro. Sobre vidrio claro el ratio no lo garantiza Radix sino el relleno del material — ver §8. En oscuro, en la tarjeta de ingreso y registro (`.q-auth-stage .q-card`) `--gray-11` vale `--gray-12`: sobre el vidrio el paso 11 bajaba a 3,64:1. Lo mismo dentro de una tarjeta elegida (`.q-choice-card--on`), donde sobre su lavado verde bajaba a 3,67:1. **Con el puntero encima** (Reflex pinta todo enlace con `--accent-8`), un enlace conserva su tinta de reposo (`--accent-a11`; con `high_contrast`, `--accent-12`) en los dos temas. Un enlace dibujado como botón (`rx.button(rx.link(…), as_child=True)`) conserva el color que Radix le da a su variante en reposo, y uno que hereda su color lleva la clase `q-link-inherit`. `qualify.css` cambia solo `color`, nunca una variable: llegaría a lo que el enlace envuelve.

### 3.2 Tipografía

- **UI:** IBM Plex Sans (400/500/600/700). **Identificadores y cifras:** IBM Plex Mono (400/500). Cargadas desde Google Fonts en `Qualify.py`; las variables Radix `--default-font-family` / `--code-font-family` se sobreescriben en `assets/qualify.css`. Fallback: `system-ui`. El kit trae Inter; **no se adopta** (§10.11).
- **Escala Radix (`size` 1-9)** con estos usos fijos por página:

| Uso | Componente | Tamaño |
|---|---|---|
| Título de página (h1) | `page_header` → `rx.heading` | 6 |
| Título de sección (h2) | `section` / `empty_state` | 4 / 5 |
| Título de entidad en tarjeta | `rx.heading` | 4 |
| Cifra en stat card | `stat_card` | text 7 bold (no es heading) |
| Cuerpo | `rx.text` | 2 (3 en nav) |
| Meta / ayuda / nota | `rx.text` + `TEXT_MUTED` | 1 |

- `.q-nums` → `font-variant-numeric: tabular-nums` (tablas, cifras). `.q-mono` → mono a 0.92em (handles, ids, fechas técnicas). `heading-letter-spacing: -0.012em`.
- El skin del kit añade peso y tracking a tres piezas y nada más: botones (700, −0.01em), badges (650, +0.03em) y cabeceras de tabla (750, +0.08em, mayúsculas, 0.7rem).
- No hay display face: el título de página en Plex Sans 600 a size 6 **es** el display. Restricción deliberada (P4/P6): la personalidad va en el material, en el mono y en las señales, no en un titular decorativo.

### 3.3 Espacio, forma, elevación, movimiento

Valores vigentes en `assets/qualify.css` (los de v2 que cambiaron se indican):

| Token | Valor | Uso |
|---|---|---|
| `T.PAGE_X` = `--q-page-x` | 2rem (1rem < 900px) | gutter horizontal de toda página |
| `T.PAD_HEADER` | `1.5rem PAGE_X 1rem PAGE_X` | bloque del título |
| `T.PAD_BODY` | `1.25rem PAGE_X 2rem PAGE_X` | todo lo demás; el `1.25rem` de arriba separa el primer bloque de la línea del header (antes `0`: quedaba pegado; QUA-146) |
| `T.PAD_EMPTY` | `4rem PAGE_X` | empty states |
| `T.SIDEBAR_W` / `T.SIDEBAR_ZEN_W` | 232px / 72px | sidebar expandida · rail zen |
| `T.GAP` | 10px (6px < 900px) | aire entre islas, panel y borde de pantalla |
| `T.CONTENT_MAX` | 1440px | tope del cuerpo en pantallas muy anchas |
| `T.DIALOG_MAX` | 28rem (448px) | ancho máximo de una confirmación corta (`confirm_dialog`) |
| Espaciado interno | escala Radix `spacing` 1-9 (4/8/12/16/24/32…) | `spacing="3"` dentro de tarjetas, `"4"` entre bloques |
| `T.RADIUS_ISLAND` = `--q-lab-radius` | **32px** (antes 0.875rem; en zen también 32px) | islas del sidebar, panel de página |
| `T.RADIUS_CARD` = `--lq-radius` | **20px** (antes 0.75rem) | `card`, overlays (popover, dropdown) |
| `T.RADIUS_CONTROL` = `--lq-radius-sm` | **12px** (antes 0.5rem) | campos, nav, thumbnails, skeleton, cápsula |
| `T.ELEV_ISLAND` = `--lq-shadow-soft` | `0 14px 36px` · claro `rgba(15,23,42,.08)` / oscuro `rgba(0,0,0,.18)` | reposo de toda superficie flotante |
| `T.ELEV_LIFT` = `--lq-shadow` | `0 24px 64px` · claro `.14` / oscuro `.28` | hover de una tarjeta **interactiva**; overlays |
| `T.ELEV_OVERLAY` = `--lq-shadow-overlay` | `0 40px 120px` · claro `.28` / oscuro `.55` | diálogos, drawer, sidebar móvil |
| `T.SPRING` = `--lq-ease-spring` | `cubic-bezier(.16, 1.18, .3, 1)` (antes `.34,1.4,.5,1`) | ancho, forma, colapso del rail, ascenso de tarjeta |
| `T.EASE` = `--lq-ease` | `cubic-bezier(.22, 1, .36, 1)` (antes `.22,.8,.25,1`) | color, opacidad, máscara, sombra |
| `T.DUR_FAST` · `T.DUR` · `T.DUR_SLOW` | 140 · 240 · 380 ms (sin cambio) | hover · elevación · colapso |
| `T.GROUND` / `T.SURFACE_BG` / `T.CARD_BG` | `--color-background` / `--color-panel-solid` / gray-2 | fondo bajo el suelo · panel de página · **legado**: la tarjeta ya no lo usa (`card` lleva `.q-card`, §3.4) |

Las sombras ya **no** salen de la rampa Radix (`--shadow-1..6`) sino de las dos del kit (`--lq-shadow-soft` reposo, `--lq-shadow` elevado) más una de overlay propia, cada una con su fuerza por tema en el puente. El par fondo/panel sigue siendo el de Radix (`--color-background` / `--color-panel-solid`): el panel de página es **opaco** a propósito (§10.12). Radios y curvas se leen de los tokens del kit: cambiar un dial o un `--lq-*` mueve todo el sistema.

Iconos: lucide, tres tamaños (`ICON_SM`=14 dentro de badges y de botones size 1, `ICON_MD`=18 en nav y en botones, `ICON_LG`=40 en empty states). Nada intermedio. Es la regla que manda (la misma de `Qualify/ui/tokens.py`). Dentro de un botón la impone el CSS, pida lo que pida la pantalla (§5.5, CONS-7, m-25418610). Fuera de los botones quedan tamaños a mano: en las pantallas, y en `Qualify/ui/` los de piezas pequeñas o sobre el video (marcas de 12 px en discos de menos de 20 px y en los puntos de unión, 11 px en los bloques de la línea de tiempo, 22 px en reproducir y pausar).

### 3.3.1 Movimiento: el mismo de la landing (m-24840374, 2026-11-16)

Pasar de qualify.la a la app tiene que sentirse como un solo producto. La landing
(`qualify-landing`, `origin/main`) y la app ya compartían las dos curvas y las tres
duraciones (`--q-ease`, `--q-spring`, 140/240/380 ms: los mismos valores en
`src/styles/tokens.css` y en `assets/qualify.css`), así que no hay tokens nuevos. Lo que se
trae son las **entradas** de la landing (`src/styles/scenes.css`, `sc-*`, y la cascada
`.q-reveal--stagger` de `global.css`), su **cargador** (`LiquidLoading`, variante «trace») y
su **apagado global** con `prefers-reduced-motion`. Sólo CSS, sin dependencias nuevas.

**El vocabulario** (todo en `assets/qualify.css`, bloque «Motion vocabulary»). Cada
keyframe dice sólo **de dónde viene** el elemento; la regla del elemento elige duración,
curva y distancia con propiedades registradas que **no se heredan** (`--q-from-x` 0,
`--q-from-y` 18 px, `--q-from-scale` 1, `--q-from-opacity` 0, `--q-pop-from` 0,3), así un
bloque anidado nunca toma la distancia de su padre.

| Keyframe | Viene de (landing) | Qué hace |
|---|---|---|
| `q-enter` | `sc-in`, `sc-from-left`, `sc-from-right`, `.q-reveal` | desde un desplazamiento y una escala. **Sólo `transform`**: la regla de la app se mantiene — una entrada congelada deja el bloque un poco corrido, nunca invisible |
| `q-fade` | `sc-fade` | desde una opacidad (0 por defecto; 0,55 en `.q-content-ready`) |
| `q-pop` | `sc-pop` | desde una escala, sobre la propiedad `scale` (no pelea con el `transform` de Sonner ni de los scripts de arrastre) |
| `q-pulse` | `sc-pulse` | sube a 1,12; siempre un número par de veces y `alternate`, para terminar en reposo |
| `q-ping` | el «ping» del cargador de scraping | un anillo que sale y se apaga (`box-shadow`) |
| `q-trace` | `LiquidLoading` «trace» (`lq-trace`) | un trazo se dibuja, se queda y se vacía por el otro extremo |

**Emparejamiento** (lo viejo de la app → lo de la landing):

| Antes (app) | Dónde | Ahora | Par en la landing |
|---|---|---|---|
| `q-settle` (8 px, 40 ms entre bloques, tope 160 ms) | entrada de toda página (`page_body`), auth, listas | `q-enter`: 18 px, **70 ms** entre bloques, desde el 6.º todos a 350 ms | `.q-reveal--stagger` |
| `q-step-in-next` / `q-step-in-back` (8 px) | cuerpo del paso a paso (§4.5) | `q-enter` con `--q-from-x` ±18 px | `sc-from-right` / `sc-from-left` |
| `q-conv-pop` (6 px abajo, 97 %) | burbujas de Conversaciones y WhatsApp (`.q-chat-msg`) | `q-enter`: el cliente entra por la izquierda, tú por la derecha, desde 90 %, con muelle; **sólo la burbuja más nueva** (la última fila del hilo): abrir un chat no repite el historial. El contenedor (`.q-wa-scroll`) recorta en horizontal | `si-in-left` / `si-in-right` (StepInbox) |
| `q-progress-in` | `progress_panel` y su comentario de etapa | `q-enter` + `q-fade` (sube 18 px y aparece) | `.q-reveal` |
| `q-content-in` (0,55 → 1) | `.q-content-ready` | `q-fade` con `--q-from-opacity: 0.55` | `sc-fade` |
| `q-orbit-rise` / `q-orbit-fade` | píldoras del «+» (`orbit_menu`) | `q-enter` (12 px) + `q-fade`; con movimiento reducido sólo `q-fade` | `sc-in` / `sc-fade` |
| `q-deck-enter` | la tarjeta de la baraja del Brand Kit | `q-enter` (14 px, 96 %) + `q-fade` | `sc-in` |
| `q-toast-pop` | toasts | `q-pop` desde 0,82 | `sc-pop` |
| `q-cr-slide-land` | una diapositiva soltada (Generador) | `q-pop` desde 1,07 | `sc-pop` |
| `q-spin` (anillo del kit) | `loading_spinner` en toda la app, también dentro de botones ocupados | `q-trace` + `q-pulse` sobre la marca Q (`MARK_Q`/`MARK_WAVES`); en `sm` (botones ocupados) `q-trace-run`, 1,6 s sin pausa, para que se lea «trabajando» | `LiquidLoading` «trace» |
| `q-conv-breathe` (infinito) | punto de no leído (Chats) · punto de grabación | `q-pulse`: el de no leído late 4 veces y para; el de grabación late mientras graba (dice «grabando») | `sc-pulse` |
| `q-pulse` del Planificador (anillo) · `q-clip-wait` | punto «en vivo» · botón de un clip que carga | `q-ping` (con `--q-ping-color`) | ping del cargador |
| `q-cr-sheen` · `q-progress-sweep` | tarjeta fantasma del Generador · barra de progreso | `q-shimmer` (eran el mismo barrido, duplicado) | — (barrido del kit) |
| — (nuevo) | icono de `empty_state` | `q-pop` con muelle (sólo escala: nunca parte de invisible) | `sc-pop` del final de cada escena |
| apagado global con `transition-duration: 0.01ms` y sin tocar retardos | toda la app | como la landing: animaciones a 0,01 ms, **retardos a 0**, transiciones a 0,01 ms (no los 0 s de la landing: así `transitionend` sigue llegando a vaul y Sonner); botones y `choice_card` no suben ni se hunden | `global.css` (KIT:869-879), `LinkButton` |
| `q-embers` / `q-frost` (infinitos) | chips de temperatura del Planificador | brasas 2 × 2,4 s, escarcha 2 × 2 s (menos de 5 s); cada vuelta empieza y termina en el aspecto de reposo, así nada salta al parar | regla de la landing: lo que se mueve solo para antes de 5 s |
| `q-step-in-*` en JS (±8 px) | paso a paso del menú de WhatsApp (`whatsapp_menu_state._guided_settle`) | ±18 px, igual que `.q-step-body` (que además recorta en horizontal: el desliz no saca barra en 360 px) | `sc-from-*` |
| — (la 404 de Reflex, en inglés y sin salida) | página no encontrada (`not_found_page.py`, ruta 404 de Reflex) | «Esta página no existe» con la escena líquida, variante «charco» (`q-nf-*`: nivel y vaivén del líquido, la Q que se mece, dos ondas; 4,8 s y para en reposo); la página entra con `.q-settle`; «Ir al inicio» lleva siempre a `/`, que ya envía a cada quien a su sitio (Inicio con sesión, la marca sin ella) | `NotFoundLiquid` «puddle» + `404.astro` |

**Se quedan como están** (la landing no tiene nada equivalente; son de una interacción
propia de la app): `q-shimmer` (skeleton, del kit), `q-progress-creep` (avance de una
espera sin progreso real), `q-drawer-in` (panel lateral), la cápsula y la etiqueta zen del
sidebar (`q-glass-shimmer`, `q-glass-travel-*`, `q-glass-label-shimmer`, del kit), la
baraja y el ordenar del Brand Kit (`q-deck-nudge`, `q-deck-float`, `q-zone-*-pop`,
`q-fly-*`, `q-rank-flash`, `q-rank-pulse`), `q-conv-pulse` (fila con mensaje nuevo),
y `q-slow-hint-show`, que no
es movimiento sino un aviso a los 12 s (por eso conserva su retardo aun con movimiento
reducido). Los botones ya se movían como los de la landing (suben 2 px, `scale(0.975)` al
pulsar): sin cambios.

**No aplica** (de la landing, no se porta):

| Landing | Por qué |
|---|---|
| `HeroDevice` (`hero-orbit`, `hero-device-float`, `hero-wave`) | es la escena de marketing del teléfono; la app no tiene hero |
| Escenas de las secciones (`FeatBrand`, `FeatCapture`, `FeatCreate`, `FeatInbox`, `FeatPublish`, `FeatTrends`, `StepBrand`, `StepInbox`, `StepSchedule`: `fb-*`, `fk-*`, `fc-*`, `fi-*`, `fp-*`, `sb-*`, `si-typing`, `ss-*`) | coreografías de demostración con tiempos fijos de varios segundos; de ellas se toman sólo las piezas sueltas (`sc-*`, `si-in-*`) de arriba |
| Revelado al hacer scroll (`.js-reveal`, `src/scripts/liquid.ts`) | depende de JS (IntersectionObserver); en la app la cascada corre al montar la página |
| `ScrapeLoader` / `ScrapeLoaderV2` | lo maneja un script (saltos al azar, progreso por `data-progress`) |
| `LiquidLoading` «charge» y «drops» | variantes alternativas de la landing; la app usa «trace», la de por defecto |
| `NotFoundLiquid` «pour» | variante alternativa; la 404 de la app usa «puddle», como la landing (tabla de arriba) |

Demo en vivo: `/design` → «Movimiento y elevación» (botón «Repetir»).

### 3.4 Material (Glass Lab)

**El material lo definen los diales del Glass Lab del kit, uno por token** (`--q-lab-*` en `assets/qualify.css`, bloque «Glass Lab dials»; refracción y frecuencia también en `LAB_REFRACTION`/`LAB_FREQUENCY` de `ui/layout.py`, que renderiza el filtro SVG `#q-refraction` una vez por `app_shell`). Son los valores del fundador del 2026-10-08. Para probar otro material: mover los diales en el Lab (`reference/liquid-glass/LiquidOS-Studio-v3.0/index.html#builder`) y copiar los números aquí — **no** se aproxima a mano.

| Dial del Lab | Token | Valor |
|---|---|---|
| Material | fórmula de `--q-glass-fill` | **Liquid** (luz que sigue al puntero + degradado a 145°) |
| Backdrop scene | `.q-ground` | **Noir** (sobre la escala de gris, §4.1) |
| Backdrop blur | `--q-lab-blur` | **0 px** |
| Surface opacity | `--q-lab-opacity` | **0.09** (9 %) |
| Saturation | `--q-lab-saturation` | **120 %** |
| Corner radius | `--q-lab-radius` | **32 px** |
| Edge highlight | `--q-lab-border` | **0.34** (34 %) |
| Refraction | `--q-lab-refraction` / `LAB_REFRACTION` | **21** (escala del `feDisplacementMap`) |
| Surface frequency | `--q-lab-frequency` / `LAB_FREQUENCY` | **9** → `baseFrequency` 0.009 (dial / 1000) |
| Optical depth | `--q-lab-depth` · `--q-lab-depth-blur` | **100 %** → opacidad 1, blur de la capa 6 px (`max(1, round(depth / 18))`, fórmula del Lab) |
| Material tint | `--q-lab-tint` · `--q-lab-tint-mix` | **el acento** (`--accent-9`, teal), nunca un hex; mezcla = opacidad × 100 % / 2.2 ≈ 4,1 % |

El Lab es dark-only: el oscuro es su material «liquid» al pie de la letra (blanco a opacidad + 0.035 → tinte a opacidad / 2.2, borde al dial de edge, highlight interior y sombra del Lab). El **claro** conserva la misma estructura (mismo tinte, mismo edge, misma saturación, misma capa de profundidad) con un blanco más lechoso: el degradado arranca en blanco al **64 %** (`opacidad + 0.55`) y cae a tinte sobre blanco al 40 %, con la luz del puntero al 60 %. Todo esto son variables `--q-glass-*` por tema, no dos árboles.

**Material por rol (D5/D6).** `backdrop-filter` se paga por elemento y por píxel; por eso no todo es vidrio:

| Rol | Dónde | Receta (`assets/qualify.css`) | ¿Blur? |
|---|---|---|---|
| **island** | islas del sidebar (`.q-island`); popover, dropdown, hover card, lista de select; diálogo, alert dialog y `drawer`; `page_header` sticky (el toast, no: §5.4) | `--q-glass-fill` + borde `--q-glass-edge` + highlight `--q-glass-hi`/`--q-glass-lo` + `--q-glass-shadow`; en las islas, además, la capa de profundidad (`::before`, un conic highlight refractado por `#q-refraction` y desenfocado 6 px), menos en la isla del menú (`.q-rail-island`): en una caja tan alta se veía como un cono de luz sobre los módulos | sí — islas: dial (0 px) + saturate 120 %; overlays 28 px / 150 %; diálogo 30 px / 160 % (y el fondo oscurecido a 8 px); header 18 px / 140 %; cápsula 18 px / 160 %, etiqueta zen 18 px / 155 % |
| **card** | `ui.card` (`.q-card`), tabla `surface`, callout `surface`, banda del stepper | `--q-card-fill` (claro: blanco 78 → 52 %; oscuro: 7,5 → 3 %), hairline `--q-card-edge`, highlight `--q-card-hi`, `T.ELEV_ISLAND`; al hover (solo `interactive`) borde `--q-card-edge-hover` + `T.ELEV_LIFT` | **no** |
| **control** | botón `soft`/`outline`/`surface`, icon button, campo, text area, select, segmented, badge, barra de progreso | `--q-control-fill/-edge/-hi/-shadow`; los campos, `--q-field-fill` (pozo hundido) y `--q-field-fill-focus` | **no** |
| **panel** | el panel de página (`.q-panel`) | `--color-panel-solid`, opaco, radio 32 px, borde `T.BORDER` | no |
| **suelo** | `.q-ground` (`app_shell`) | escena Noir: degradado a 140° de `--color-background` → gray-3 → gray-5, una luz blanca arriba a la derecha, dos resplandores de zona (`accent-a4`/`iris-a4`, en oscuro a6) y rayas diagonales casi invisibles | no |

**Nunca blur en grids** (tiles del planificador, galería de borradores, catálogo) y **tope de 8 superficies con `backdrop-filter` por pantalla**; el lote 6 lo mide.

**El puente `--lq-*` (D2).** Los tokens del kit existen en `.radix-themes` con sus propios nombres, **mapeados a Radix** para que la paleta siga siendo nuestra y claro/oscuro salgan gratis:

| Token del kit | En Qualify |
|---|---|
| `--lq-bg` / `--lq-bg-elevated` | `--color-background` / `--color-panel-solid` |
| `--lq-text` / `-soft` / `-faint` | `gray-12` / `gray-11` / `gray-9` |
| `--lq-accent` / `--lq-accent-2` | `accent-9` / `accent-8` (el «cian» del kit es nuestro paso claro del acento) |
| `--lq-success` / `--lq-warning` / `--lq-danger` | `grass-9` / `amber-9` / `tomato-9` |
| `--lq-glass-alpha` / `-hover` · `--lq-blur` · `--lq-saturation` · `--lq-border-alpha` | los diales (`--q-lab-opacity` (+0.04 al hover), `--q-lab-blur`, `--q-lab-saturation`, `--q-lab-border`) |
| `--lq-radius-sm` / `--lq-radius` / `--lq-radius-lg` | 12px / 20px / `--q-lab-radius` (32px) |
| `--lq-shadow-soft` / `--lq-shadow` / `--lq-shadow-overlay` | por tema (tabla §3.3) |
| `--lq-ease` / `--lq-ease-spring` | las dos curvas (§3.3); `--q-ease`/`--q-spring` las leen |
| `--lq-duration` · `--lq-control-height` | 420 ms · 46 px — **solo registro**: las duraciones siguen siendo 140/240/380 ms y los controles conservan la escala de tamaños de Radix |

**`liquidos.css` NO se carga en runtime.** Cargarlo tal cual era dañino: sus resets de `:root`/`body`/`button`/`a` son dark-only (fondo `#070a12`, Inter, foco cian) y pelearían con Radix, y sus reglas `.lq-*` apuntan a marcado que Reflex nunca emite. En su lugar, **cada componente del kit se redibuja sobre el selector Radix que lo renderiza** (bloque «Liquid Glass: Radix skin», §5) con los valores del kit escritos en estos tokens. El kit vendorizado es contra lo que se hace diff cuando una regla del skin se pone en duda.

---

## 4. Layout

### 4.1 El shell: islas de vidrio sobre el suelo

```
  ┌────────────┐ ┌────────────────────────────────────────────────┐
  │▣ Negocio ▾⇤│ │ Título de página [badge]        [acciones] [◐] │ ← page_header (vidrio, sticky)
  │Respaldo de │ │ subtítulo muted                                │
  │  ◎ Qualify │ │                                                │
  └────────────┘ │ ┌──────────┐ ┌──────────┐ ┌──────────┐         │
  ┌────────────┐ │ │stat_card │ │stat_card │ │stat_card │  ← page_body (gutter PAGE_X)
  │ Inicio     │ │ └──────────┘ └──────────┘ └──────────┘         │
  └────────────┘ │ callout (si hay error de acción)               │
  ┌────────────┐ │ ┌────────────────────────────────────────────┐ │
  │ ATIENDE    │ │ │ card / tabla / lista …                     │ │
  │ Por respond│ │ └────────────────────────────────────────────┘ │
  │ WhatsApp   │ │                                                │
  └────────────┘ │                                                │
  ┌────────────┐ │                                                │
  │ PUBLICA    │ │                                                │
  │ Crear publ.│ │                                                │
  │ Por aprobar│ │                                                │
  │ Tu semana  │ │                                                │
  │ Publ. ahora│ │                                                │
  └────────────┘ │                                                │
  ┌────────────┐ │                                                │
  │ Resultados │ │                                                │
  │ Creadores ·│ │  (· = «Pronto», en texto)                      │
  │ Oportunid.·│ │                                                │
  └────────────┘ │                                                │
  ┌────────────┐ │                                                │
  │ TU NEGOCIO │ │                                                │
  │ Tu marca   │ │                                                │
  │ Tus product│ │                                                │
  │ Tus redes  │ │                                                │
  │ Config.    │ │                                                │
  │ ───────────│ │                                                │
  │ ⇥ Salir    │ │                                                │
  └────────────┘ └────────────────────────────────────────────────┘
```

```python
from .ui import app_shell, page_header, page_body

def leads_index() -> rx.Component:
    return app_shell(
        page_header("Clientes interesados", "Personas que te dejaron sus datos para que las contactes.", badge=rx.badge("12", ...)),
        page_body(_body()),
    )
```

- `app_shell(*children, rail=True)`: el **suelo** de la app (`.q-ground`, la escena Noir de §3.4) con dos cosas flotando encima — el sidebar (`nav` sticky, islas de vidrio) y el panel de página (`main`, **opaco**, `--color-panel-solid`, radio 32 px, `T.ELEV_ISLAND`). Renderiza una vez el filtro SVG `#q-refraction` del que todas las islas refractan. **El panel es el contenedor de scroll, no el documento**: mide exactamente `calc(100vh - 2 * gap)` y una página lo llena con `flex`/`height`, nunca con su propio `100vh`. `rail=False` deja el panel solo (el wizard del Brand Kit). El ítem activo se deriva de la ruta.
- `page_header(title, subtitle=None, *actions, badge=None, kicker=None)`: h1 (size 6; size 5 en el celular, §11.9) + subtítulo; a la derecha, `actions` y el toggle de modo. Desde v3 es **una lámina de vidrio pegada arriba del panel** (`.q-page-header`: `position: sticky`, `--q-header-fill`, blur 18 px): el título y las acciones siguen al alcance mientras el cuerpo pasa por debajo. El relleno es blanco al 0,90 en claro y el del diálogo (`--q-dialog-fill`, 0,84) en oscuro: debajo pasan fotos y videos, y con menos el subtítulo gris bajaba de 4,5:1. `badge` va **junto al título** y describe la página ("demo", un conteo), nunca es una acción.
  - **Encabezado de página en el teléfono (≤ 640 px, m-25142793): se recoge al bajar.** Arriba de la página se ve todo: «Estás en {negocio}», el `kicker` si lo hay, el título y el subtítulo. Al bajar, el chip, el `kicker` y el subtítulo se van con el contenido y **solo queda fija la barra**: título (+ `badge`), las `actions` y el toggle de modo **en la esquina superior derecha**, con el mismo vidrio del header y su línea inferior. Alto fijo medido a 360 px: **60 px con un título corto y sin acciones** (antes ≈ 210 px); 76 px si el título necesita dos líneas (el título **nunca se corta**: se parte en dos líneas y el toggle sigue en su esquina); **con acciones, una fila más por cada fila de acciones**, siempre debajo del título y a lo ancho (m-25418612): 108 px con una acción y 48 px más por cada fila siguiente (el selector de número de WhatsApp ocupa la suya). Cómo: en el teléfono la lámina `.q-page-header` pasa a `display: contents` y la que es `sticky` es `.q-page-head-bar` (un `sticky` sólo se pega dentro de su padre: la barra tiene que ser hija de la columna del panel, no de un envoltorio que se va). Por eso el chip, el `kicker` y el subtítulo tienen una **copia fuera de la barra** (`.q-page-head-top`, `.q-page-head-sub`) y otra dentro de la columna del título (`.q-page-head-wide`); cada copia es `display: none` en el otro ancho, así se lee y se recorre con Tab una sola. El `h1` lleva `aria-describedby` hacia el subtítulo (`SUBTITLE_ID`), así un lector de pantalla oye la descripción con el título aunque en el teléfono el subtítulo quede después de los botones. Sigue habiendo **una** superficie con `backdrop-filter` en el header (la barra). La barra respeta `env(safe-area-inset-top)`. `--q-sticky-header-height` (`glass-nav.js`) mide lo que de verdad queda fijo y quien necesite el borde del header desde JS usa `T.pinned_header_js(...)`, no `.q-page-header` a secas. **Desde 641 px la fila se alinea arriba** (columna del título y cada acción, que bajan debajo de la columna, a la izquierda, cuando no caben) y el header queda fijo entero. El toggle no está en el flujo: siempre en la esquina superior derecha, centrado en la primera línea de 44 px (el título o, si hay «Volver», el enlace), a la misma altura en toda pantalla (m-25418612). Fuera de alcance: la cabeza del asistente (`step_head`).
  - **Con un chat abierto en el computador (≥ 1024 px, m-25453527): la página no se desplaza.** El chat toma el alto que le deja la cabeza de la página (sin medidas fijas: si la cabeza crece, crecen menos los mensajes) y la lista se desplaza por dentro. En una ventana de hasta 850 px de alto la cabeza **oculta además el subtítulo**, como en el teléfono; el `h1` lo sigue nombrando. Los mensajes no bajan de 12rem (salvo con «Botones» abierto, ver abajo); una ventana demasiado baja para cabeza + mensajes + caja de respuesta sí desplaza la página, y **hasta 660 px de alto la caja de respuesta queda además fija al pie** (los mensajes pasan por debajo). **En una ventana baja** (hasta 760 px de alto; hasta 860 px desde 1440 de ancho; hasta 930 px entre 1024 y 1279) se aprieta el aire de arriba (cabeza, pestañas con «Estás viendo» al lado de su lista, relleno de la tarjeta) y **las herramientas de la respuesta van en una sola fila que se desliza de lado**, con el borde desvanecido; con el teclado cada una entra completa (`assets/inbox-chat.js`). **Con «Botones» abierto**, a cualquier alto, los mensajes ceden su espacio al editor **hasta 5,5rem**, con el más reciente a la vista, antes de que la página se desplace («Mensajes guardados» es un panel flotante y no cuenta). No siempre alcanza: en Instagram, por encima de los límites de la ventana baja, la página todavía se desplaza algo (sin opciones, en las medidas probadas: hasta 80 px con «Qualify te sugiere» abierto y 30 px en 1280×761 con la columna cerrada). En Instagram, además, el editor crece con cada opción agregada: en 1366×660 y 1280×720 la página vuelve a desplazarse desde la primera. La lista de chats muestra la fila del chat abierto **una sola vez, al abrirlo** (se desplaza solo ella, sin animación): si la fila aparece después («Ver más», la actualización cada 15 s, otro filtro) la lista no se mueve, y tampoco se mueve a quien ya se haya desplazado por su cuenta. Desvanece su borde inferior mientras queden chats debajo.
- `page_body(*children, spacing="4", align_items="start")`: aplica el gutter y el tope de ancho, y hace **entrar los bloques escalonados** al cargar (`.q-settle`, 40 ms entre hijos, tope a partir del quinto; sólo `transform`, nunca opacidad — una entrada no puede ser el único camino al contenido). Los hijos **no** llevan padding horizontal propio.
- `section(title, *children, description=None, actions=())`: h2 con descripción y acciones para dividir un cuerpo largo.

### 4.2 El sidebar: vidrio líquido, zonas y modo zen

El menú sigue el mapa de `docs/ux-guia-navegacion.md` §3 (NAV-1, m-24842957): está ordenado por los **trabajos del dueño** —qué me toca hoy, atender, publicar, cómo me va— y al pie lo que se toca poco. Las dos zonas teñidas son las mismas dos de antes, con nombre nuevo y el mismo tinte («Escuchas» → **Atiende**, «Publicas» → **Publica**).

| Isla | Contiene | Tinte (lavado bajo el vidrio) |
|---|---|---|
| Negocio (arriba) | una fila: logo de Tu marca (ficha neutra, `contain`; sin logo, la tienda) · nombre ▾ (abre «Cambiar de negocio» con 2+ negocios; con uno no es botón) · «Contraer el menú» 44×44 (⌘ .). Contraído, el logo **es** «Expandir el menú», arriba, y al pasar el puntero muestra el icono de panel. En el cajón del teléfono, «Cerrar el menú» (×) ocupa el lugar de Contraer. Debajo, «Con el respaldo de ◎ Qualify» → `LANDING_URL` (m-24976899) | neutra |
| Inicio | Inicio (`/`) | neutra |
| **Atiende** (`listen`) | Por responder · WhatsApp | `accent` alfa 3, línea alfa 6 |
| **Publica** (`publish`) | Galería · Crear publicación · Por aprobar · Tu semana · Publicar ahora · Anuncios | `iris` alfa 3, línea alfa 6 |
| Resultados | Resultados · Creadores «Pronto» · Oportunidades «Pronto» | neutra |
| **Tu negocio** (pie) | Tu marca · Tus redes · Configuración · Salir | neutra |

**Entradas «Pronto» (N10):** llevan la palabra «Pronto» en texto (`soon_badge()` de `ui/primitives.py`, el único «Pronto» de la app, que el modo zen oculta junto con la etiqueta) y **siempre son un enlace**: abren su propia pantalla, que dice qué viene y ofrece un botón a algo que funciona hoy (`empty_state(action=)`). Nunca una fila muerta ni una pantalla vacía. Ninguna demo ni herramienta del equipo (`/design`) entra al menú del cliente.

**El menú es vidrio líquido** (`assets/qualify.css` «Liquid glass menu» + `assets/glass-nav.js`; adaptado de `real-liquid-glass-os-effect.html`, un dock horizontal, a nuestras islas verticales):

- **Islas** (`.q-island`, `_island` en `layout.py`): material *island* de §3.4 — relleno `--q-glass-fill`, borde al dial de edge, highlight interior, capa de profundidad refractada, `backdrop-filter` con los diales. El tinte de zona es un **lavado alfa debajo del vidrio** (`--q-zone-tint` → alfa 3, `--q-zone-line` → alfa 6, puestos por `T.zone_tint`/`T.zone_line` como custom properties): un paso opaco taparía el suelo que el vidrio debe refractar. `flex-shrink: 0`: una isla nunca se encoge para caber (con `overflow: hidden` recortaría sus filas); el nav scrollea.
- **Luz del puntero**: el relleno «liquid» tiene una luz suave que sigue al cursor (`--q-pointer-x/y`, escritas por el script en la isla bajo el puntero). Apagada con puntero grueso (táctil), con `prefers-reduced-motion` y, en oscuro, en todo el menú: ahí le quitaba contraste al texto (m-25418607).
- **La cápsula** (`.q-glass-blob`, una por isla, **dentro** de la isla — obligado: `backdrop-filter` hace de cada isla un stacking context, y una cápsula fuera sólo podría pintar sobre toda la isla o debajo, nunca entre su relleno y sus filas). Es el único resalte del menú: **su estado de reposo es la fila activa** (`aria-current="page"` en el link de la fila), sin palabra. Vuela a la fila bajo el puntero con la coreografía del dock (la palabra sale primero, el vidrio arranca a los ~40 ms, la palabra nueva crece a los ~235 ms), se deforma en la dirección del viaje (`skewY` ±2,5°, estirón y asentamiento; menos que los 7° del dock porque nuestras filas son anchas), y el icono de la fila se levanta 1 px. Al cambiar de isla, la anterior se apaga y la nueva entra deslizándose por el borde por el que llega. **Teclado igual que puntero** (`focusin`/`focusout`). Al salir, vuelve a reposo tras 120 ms. Mientras está en otra fila, la de la página actual conserva un fondo plano y quieto (`gray-a4`, m-25418607).
- **La etiqueta zen** (`.q-glass-label`): con el rail contraído, el nombre aparece al lado del rail como una segunda pieza de vidrio con **cuello** apuntando a su fila, creciendo desde un desenfoque (`blur(5px)` → 0). Fija en el viewport (el nav recorta su overflow), sólo con puntero fino. Sustituye al tooltip `::after` de v2, que el `overflow: hidden` de la fila recortaba y nunca se veía.
- **Sin script = fallback plano**: hasta que `glass-nav.js` marca el nav con `data-glass`, la fila activa lleva `accent-a4` y el hover `gray-a3` (`.q-sidebar:not([data-glass])`). Un documento sin JS sigue diciendo dónde estás.
- **Carga del script**: `rx.el.script(src="/glass-nav.js", async_=True)` **dentro de `sidebar()`**, no en `rx.App(head_components=…)` — medido 2026-10-08, `head_components` pasa por react-helmet y no inyecta nada en el build de desarrollo (§10.14). El script se guarda de correr dos veces (`window.__qGlassNav`), delega todo al documento y se re-asienta con un `MutationObserver` filtrado (sólo mutaciones que tocan un sidebar; nunca las de sus propios nodos) y un `ResizeObserver`, así sobrevive a que Reflex remonte el sidebar en cada cambio de ruta y a la transición de ancho del zen. **Sólo después de la hidratación** (`rx.cond(_after_hydration(), …)`, 2026-11-14): desde m-24993451 la fila activa ya viene en el HTML prerenderizado, y si el script pone la cápsula antes de que React hidrate, React descarta el documento entero (error #418), vuelve a añadir `__reflex_global_styles` detrás de los estilos de emotion y los controles del teléfono aparecen en escritorio. Ningún script que toque el DOM de React debe correr antes de la hidratación: envuélvelo en `rx.cond(_after_hydration(), …)` (`Qualify/ui/layout.py`) como `glass-nav.js`, nunca en `head_components` ni en el `<head>`. El mismo archivo mide `--q-sticky-header-height` (PASOS-10), que ahora también se calcula después de la hidratación; hasta entonces vale el respaldo de 8rem.

Tres reglas que sostienen esto:

1. **El tinte es superficie, no señal.** Se queda en alfa 3 (lavado) y alfa 6 (línea): agrupa, pero no puede confundirse con un estado (P1/P2). Subirlo es una decisión consciente, no un ajuste.
2. **Resultados y Tu negocio viven fuera de las zonas de color**: miden cómo le va al negocio o son lo que el negocio *es*, no conversación ni publicación.
3. **Salir cierra la sesión; cambiar de negocio no es salir.** Con dos negocios o más, el nombre de arriba del menú abre la lista y «Cambiar de negocio» pasa al otro sin volver a entrar (ADR 43, que reemplazó «`1 login = 1 negocio`, sin switch»). Sin sesión (`/design`) el nombre cae a «Qualify».

**Zen** (`NavState.zen`, botón en la isla del negocio o `⌘ .`): el rail se contrae a 72 px con muelle, las etiquetas se **revelan con máscara** (`clip-path`) en vez de fundirse, y el nombre aparece en la etiqueta de vidrio de arriba. Todo el colapso es **una clase** (`q-zen`) en el `nav`: las reglas viven en `assets/qualify.css`, no en condicionales de Python — así el navegador puede animarlo y no hay dos árboles que mantener. El estado vive en la sesión del servidor, nunca en el navegador: persistir en el cliente exigiría clave namespaced por tenant y purga en logout (regla firmada), y para un modo de vista no compensa.

**Móvil (< 640 px):** el sidebar es un overlay fijo cerrado por defecto, abierto por el botón hamburguesa (`_mobile_nav_toggle`, fuera del sidebar porque el drawer empieza cerrado) con un fondo que lo cierra al tocar fuera; elegir una página también lo cierra. **Decidido (decisión 5, 2026-10-23):** el botón ☰ se sustituye por la barra inferior de §4.4, cuyo «Más» abre este mismo cajón; con el PR de código de NAV-7 el ☰ desaparece.

### 4.3 Reglas de página

1. Toda página de negocio lleva el sidebar completo y el toggle de modo en el header. Solo `/login`, `/registro` y el wizard del Brand Kit (`rail=False`) no llevan sidebar.
2. El header no scrollea con contenido pesado — y ahora literalmente: es sticky. Lo que "vive" arriba son controles de página (selector de cuenta, botón de actualizar), no contenido. En el teléfono sólo queda fija su línea de título, acciones y toggle (m-25142793, §4 `page_header`).
3. Densidad: tablas para listas homogéneas y comparables (leads, menciones); tarjetas para entidades con estados y acciones propias (conexiones, reels). No mezclar en la misma lista.
4. Responsive: el gutter baja a 1rem y el aire entre islas a 6px por debajo de 900px; grids usan `rx.breakpoints(…)`; tablas envuelven en `overflow_x="auto"`; por debajo de 640px el sidebar es drawer (§4.2) y, con NAV-7, aparece la barra inferior (§4.4).
5. **Toda fila del sidebar usa la misma geometría** (`_nav_row`): el envoltorio — link o botón — no lleva padding ni fondo propio (el fondo es la cápsula). Es lo que garantiza que en zen todos los iconos caigan en la misma columna y que la cápsula mida lo mismo en todas las filas.
6. **Presupuesto de vidrio:** ≤ 8 superficies con `backdrop-filter` por pantalla (el shell gasta: islas del sidebar + header sticky; un overlay abierto, una más). Nada de vidrio dentro de grids.

### 4.4 Barra inferior del celular (patrón nuevo · NAV-7, m-24842964)

> **Estado:** patrón **construido** en `feat/m-24842964-barra-inferior` (`_bottom_bar()` en `Qualify/ui/layout.py`, bloque «Bottom bar» de `assets/qualify.css`, muestra en `/design`, `Qualify/test_bottom_bar.py`), pendiente de que el fundador apruebe esta sección y haga merge. Decisión 5 del fundador (2026-10-23, `docs/ux-guia-navegacion.md` §6 y §7): «Sí, barra inferior de 4 accesos (Inicio · Por responder · Crear · Tu semana) + «Más». Se documenta primero en `docs/design-system.md` como patrón nuevo y luego se construye.» Es el **único componente nuevo** que admite la épica de UX (`docs/epica-ux-navegacion-experiencia.md`); no abre la puerta a otros (§9.1-8). El PR de código de NAV-7 se abre **después** de que el fundador apruebe esta sección, y la implementa tal cual o la corrige aquí primero.

**Para qué.** El dueño usa Qualify con una mano, entre cliente y cliente. Hoy, en el celular, todo el menú está detrás de ☰: llegar a lo de todos los días cuesta dos toques y estirar el pulgar hasta la esquina de arriba. La barra deja **lo que más usa a un toque y al alcance del pulgar**; lo demás sigue en el cajón de siempre, detrás de «Más».

```
  ┌──────────────────────────────────────┐  360 px
  │ Título de página           [acción]  │ ← page_header (sin ☰ encima)
  │                                      │
  │  … cuerpo de la página …             │
  │                                      │
  │  (relleno inferior = alto de barra)  │
  │ ╭──────────────────────────────────╮ │
  │ │ [casa] [chat]3 [vara] [cal]1 [≡]2│ │ ← barra: isla opaca, radio 32 px
  │ │Inicio  Por   Crear  Tu     Más   │ │
  │ │      responder      semana       │ │
  │ ╰──────────────────────────────────╯ │
  │          ▔▔▔ (zona segura) ▔▔▔        │
  └──────────────────────────────────────┘
```

**Cuándo aparece.** Exactamente donde el sidebar deja de verse y pasa a cajón: **≤ 640 px** (el mismo `@media (max-width: 640px)` de §4.2). Por encima de 640 px **no existe** (`display: none`, fuera del orden de tabulación): el sidebar ya da esos accesos y una segunda navegación los duplicaría. Un solo punto de corte para «modo celular»: si algún día sube (la ficha del ticket habla de «< 768 px»), suben juntos el cajón y la barra, nunca uno solo — ver «Pendiente de confirmar» abajo. Solo con sesión y `rail=True`: no hay barra en `/login`, `/registro` ni en el asistente de la marca, igual que no hay sidebar.

**Los cinco accesos** (en este orden, de izquierda a derecha; nada más, nunca configurable):

| # | Texto | Icono (lucide, `ICON_MD`) | Destino | Contador (N11) |
|---|---|---|---|---|
| 1 | Inicio | `house` | `HOME_ROUTE` | — |
| 2 | Por responder | `messages-square` | `RESPOND_ROUTE` | el de «Por responder», tono `warn` |
| 3 | Crear | `wand-sparkles` | `/create` | — |
| 4 | Tu semana | `calendar-days` | `/planner` | el de «Tu semana», tono `neutral` |
| 5 | Más | `menu` | abre el cajón (`NavState.toggle_mobile_nav`) | publicaciones por aprobar (lo único con contador que no está ya en la barra: los chats de WhatsApp van dentro de «Por responder»); tono `neutral` |

- **Mismos nombres, mismos iconos, mismas rutas que el sidebar (N1).** La barra no define rutas propias: lee las constantes de `layout.py` (`HOME_ROUTE`, `RESPOND_ROUTE`, …), así cuando Inicio, «Por responder» o «Resultados» cambien de ruta (NAV-4, ATENDER-1, RESULTADOS-5), la barra los sigue sola. «Crear» es la **forma corta aprobada** de «Crear publicación» (la decisión 5 la nombra así); es la única forma corta de la barra.
- **Los contadores son los del menú** (`NAV_COUNTERS` y `PendingState`, NAV-6 · m-24842963): mismo `tone_badge`, mismo `badge_text` (nada en 0, «99+» pasado el tope), mismo latido. La barra no consulta nada por su cuenta. «Más» cuenta solo lo que **no** está ya a la vista en la barra, para que ningún pendiente se cuente dos veces.
- **«Más» reemplaza al botón ☰ flotante** (`_mobile_nav_toggle`), que hoy tapa la esquina del título. El cajón, su fondo y su comportamiento no cambian (fuera de alcance de NAV-7); solo cambia el botón que lo abre. Al abrirse, el cajón queda **por encima** de la barra. Abierto, el «atrás» del celular lo cierra sin salir de la pantalla (N5), Escape también y el foco vuelve a «Más»; Tab no sale del cajón; al cargar la página siempre está cerrado. Cerrarlo de otra forma o tocar un enlace no deja una entrada de más en el historial (`Qualify/ui/drawer_history.py`, m-25434921).

**Anatomía y tokens** (todo existente; ningún token, color ni sombra nuevos):

| Parte | Regla |
|---|---|
| Contenedor | `<nav>` fijo abajo: `left`/`right` = `T.GAP` (6 px en celular), `bottom` = `calc(T.GAP + env(safe-area-inset-bottom))`. Es una **isla**: radio `T.RADIUS_ISLAND` (32 px), sombra `T.ELEV_ISLAND`, borde `T.BORDER` |
| Material | **opaco**, `--color-panel-solid` — el mismo del botón ☰ de hoy y del panel de página (§10.12). Sin `backdrop-filter`: el contenido pasa por debajo al desplazarse y el texto de la barra tiene que leerse igual sobre cualquier foto; además no gasta presupuesto de vidrio (§4.3-6) |
| Celdas | cinco del **mismo ancho** (`flex: 1`), icono arriba y texto debajo, centrados. A 360 px: (360 − 2 × 6) / 5 ≈ **69 px de ancho**; alto mínimo **56 px** (60 px si algún texto parte en dos líneas). Toda la celda es el objetivo, nunca solo el icono: **≥ 44 × 44 px siempre** (N12) |
| Texto | `rx.text` size 1, peso 500, `gray-11`; **puede partir en dos líneas** («Por / responder», «Tu / semana»), interlineado 1.1, **nunca** puntos suspensivos ni recorte |
| Icono | `ICON_MD` (18 px), `gray-11` |
| Activo | la celda de la página actual: icono y texto `gray-12` (§12.9-4; hoy el código sigue en `accent-11`), peso 600, y una cápsula `accent-a4` detrás del icono, radio `T.RADIUS_CONTROL` (el mismo resalte plano del menú sin script, §4.2). Tres señales a la vez — color, peso y forma — nunca solo el color (P1). Se deriva de la ruta igual que en el sidebar: `/planner/…` marca «Tu semana». Si la página actual no es ninguna de las cuatro (Tu marca, WhatsApp, Por aprobar…), el resalte va a **«Más»**: siempre hay una celda que dice «estás por aquí» |
| Contador | `tone_badge(texto, tono)` en la esquina superior derecha del icono (`position: absolute`, como `.q-menu-count` de hoy): no agranda la celda ni empuja el texto. Nada se dibuja en 0 |
| Capas | `z-index: 50`: por encima del panel; por debajo del fondo del cajón (55), del cajón (60), de los diálogos, `drawer` y toasts de Radix. Un diálogo o un `drawer` abierto tapa la barra; la barra nunca tapa un diálogo |
| Movimiento | solo cambio de color/peso con `T.DUR_FAST` y `T.EASE`; la cápsula de vidrio del sidebar **no** se porta a la barra. Nada se mueve con `prefers-reduced-motion` |

**No tapa contenido ni botones principales.** El panel de página reserva abajo el alto de la barra: en ≤ 640 px, `page_body` lleva un relleno inferior de `alto de la barra + 2 × T.GAP + env(safe-area-inset-bottom)` (una variable CSS del shell, p. ej. `--q-bottom-bar-h`, en `assets/qualify.css`; ninguna página la escribe a mano). Lo que hoy se pega al pie de una pantalla (barras de acción de un asistente, pie de un formulario largo) se pega **encima** de la barra, no detrás. El pie del `drawer` no cambia: el `drawer` es pantalla completa en el celular y queda por encima de la barra.

**Zona segura.** En teléfonos con barra de gestos el borde inferior lo ocupa el sistema; `env(safe-area-inset-bottom)` solo vale algo si la página declara `viewport-fit=cover` en su `<meta name="viewport">`. El PR de código lo añade (hoy la app no lo declara) y comprueba que el header y los bordes no se metan bajo la muesca.

**Teclado del celular.** Mientras un campo de texto tiene el foco, la barra se oculta (el teclado ya ocupa media pantalla y la barra quedaría flotando sobre él); vuelve al soltar el foco. Si en el PR de código esto no se logra solo con CSS (`:has(:focus)` sobre el shell), se mide y se documenta aquí antes de añadir script.

**Accesibilidad.**

- Es un `<nav aria-label="Accesos rápidos">`, distinto del `<nav aria-label="Secciones">` del sidebar, y va en el documento **después** del `<main>` (el lector de pantalla y el teclado llegan primero al contenido).
- Las cuatro primeras celdas son **enlaces** reales (`<a href>`), con `aria-current="page"` en la activa; «Más» es un **`<button>`** con `aria-expanded` (abierto/cerrado) y `aria-controls` apuntando al sidebar — no navega, abre.
- El texto se ve siempre: ninguna celda es solo un icono. Con contador, el nombre hablado es el del menú (`entry_aria_label`: «Por responder: 3 personas esperan tu respuesta»); «Más» usa el de hoy del botón ☰ (`menu_button_aria_label`) ajustado a lo que cuenta.
- Foco visible: el `:focus-visible` de siempre (borde de 2 px, §8), dibujado **dentro** de la celda para que el borde redondo de la isla no lo recorte.
- Nada solo al pasar el mouse (N12): cualquier estilo de `:hover` va dentro de `@media (hover: hover)`.
- Contraste: texto `gray-11`/`accent-11` sobre `--color-panel-solid` opaco (§8). En claro, `accent-11` es la tinta de texto, o sea el paso 12 del verde (§10.20-6); en oscuro, el paso 11.

**Textos** (cliente, `qualify-copy-es`): «Inicio» · «Por responder» · «Crear» · «Tu semana» · «Más» y «Accesos rápidos» (solo lectores de pantalla). Ninguno insinúa que Qualify actúa solo (N13): son lugares, no acciones automáticas.

**Dónde vive en el código** (para el PR de código; carril NAV):

- `Qualify/ui/layout.py`: una lista `NAV_BOTTOM` con los cuatro accesos tomados de las mismas tuplas `Item` del sidebar, y `_bottom_bar()` renderizada por `app_shell` en lugar de `_mobile_nav_toggle()`. El estado sigue en `NavState` (servidor, sin `LocalStorage`: la barra no guarda nada en el navegador).
- `assets/qualify.css`, bloque del shell (es pieza compartida, no de un dominio, §9.1-9): la barra, el relleno inferior del panel y el `@media (max-width: 640px)`.
- `/design` (`styleguide_page.py`): un ejemplo a 360 px con un contador en «Por responder» y el resalte en «Tu semana».
- Un test offline (junto a `test_nav_one_name.py`) que falle si la barra usa un texto, icono o ruta distintos del sidebar (salvo «Crear»), si tiene más o menos de cinco celdas, o si un contador no sale de `NAV_COUNTERS`.

**Hecho cuando** (criterios del ticket m-24842964): a 360 px se ven los 4 accesos + «Más», cada objetivo ≥ 44 px, y la barra no tapa contenido ni botones principales; por encima de 640 px no aparece; revisión local `ux-designer` (`qualify-ux` §6) antes de abrir el PR; prueba a 360 px de cada ruta tocada (N12); `just ci-lint` y `just ci-test` en verde; capturas claro / oscuro / 360 px en el PR.

**Pendiente de confirmar por el fundador** (no bloquea esta documentación; se resuelve al aprobarla):

1. **Punto de corte: 640 px o 768 px.** La ficha del ticket dice «< 768 px»; la app pasa a cajón a 640 px. Este patrón elige **640 px** para que nunca convivan sidebar y barra (entre 641 y 767 px se verían las dos). Si se prefiere 768 px, el cajón sube con ella en el mismo PR.
2. **«Por responder» en dos líneas.** Cabe en dos líneas a 360 px sin recorte. La alternativa sería una forma corta («Responder»), que rompería N1 con el sidebar; por eso no se propone.


### 4.5 Marco de paso a paso (patrón nuevo · PASOS-1, m-24852240)

> **Estado:** **aprobado por el fundador el 2026-10-25** («Sí, tal cual»,
> `docs/epica-ux-pasos-navegacion-interna.md` §4); falta construirlo (PASOS-2, m-24852241). La
> evidencia está en `docs/ux-navegacion-pasos-2026-10-24.md` (H1–H8): 10 asistentes arman a mano su
> «Paso N de M» y su fila «Atrás · Siguiente», y en ninguno quedan a la vista.

**Para qué.** Que el dueño sepa siempre **dónde está, cuánto le falta, cómo vuelve y cómo sigue**,
sin tener que desplazarse. Es la **anatomía del `drawer`** (§5.8: cabeza fija, cuerpo que se
desplaza, pie fijo) llevada también a los asistentes de página completa, con la misma cabeza en
todos.

```
  ┌──────────────────────────────────────┐  360 px
  │ ‹ Tus publicaciones    Paso 2 de 4   │ ← CABEZA (fija): volver con destino + paso real
  │ ▓▓▓▓▓▓▓▓▓▓▓░░░░░░░░░░░░░░░░░░░░░░░░ │   + barra de avance
  │ ¿Qué quieres decir?                  │   + nombre del paso (el h1)
  ├──────────────────────────────────────┤
  │  … contenido del paso (se desplaza)… │ ← CUERPO
  ├──────────────────────────────────────┤
  │ [ Atrás ]        [   Siguiente   ]   │ ← PIE (fijo): en el celular ocupa el lugar
  │        Seguir después                │   de la barra inferior (§4.4)
  └──────────────────────────────────────┘
```

**Cuándo se usa.** En todo flujo de **más de un paso**. Si es de página completa (Tu marca, Crear
publicación, Publicar ahora, el menú automático de WhatsApp), lleva el marco entero. Si va dentro
de un `drawer` (agregar producto, programar, promoción, mensaje aprobado), solo pasa la **cabeza**
al encabezado fijo del cajón; el pie del cajón ya es este pie. Un formulario de un solo paso no
lleva marco.

**La cabeza** reemplaza a `page_header` mientras dura el asistente; no se suma a él, así el título
de la página no ocupa media pantalla.

1. **«‹ destino»** arriba a la izquierda: el nombre del lugar al que vuelve (N7), por ejemplo
   «‹ Tus publicaciones», «‹ Tu semana» o «‹ Inicio». Toma `?volver=` (N4) y, si no lo hay, el
   módulo del menú. Está en **todos** los pasos, también en el primero, porque es la salida
   (arregla H1). Dentro de un cajón, la salida es el ✕ «Cerrar», que ya existe.
2. **«Paso N de M»** a la derecha, en texto, con **M real**: los pasos que se saltan no cuentan.
   Debajo va una **barra de avance** de 4 px en acento: es texto y forma a la vez, nunca solo color (P1).
3. **El nombre del paso**, en palabras del dueño, es el único `h1` de la pantalla (§8).
   `stepper()` se queda como **opción** debajo del título en escritorio cuando los pasos se pueden
   recorrer de a saltos (Tu semana). En el celular no se muestra: la barra lo reemplaza.

**El pie** es la isla opaca de la barra inferior (§4.4): mismo material, mismo radio, misma altura
reservada (`--q-bottom-bar-h`) y la misma zona segura.

1. A la izquierda va **«Atrás»** (soft, gris): retrocede un paso y conserva lo escrito. No aparece
   en el paso 1, donde la salida está en la cabeza.
2. A la derecha va el **botón principal** (sólido, ancho, ≥ 44 px): «Siguiente», y en el último
   paso un verbo que dice quién actúa y qué pasa (N13): «Crear», «Programar para el jueves»,
   «Publicar en Instagram». Si el paso todavía no es válido, el motivo se lee **junto** al botón
   (regla de §5.8). En escritorio el motivo va **en su propia fila**, encima de los botones y a
   todo el ancho del pie (m-24993023): en una sola fila, un panel estrecho dejaba su columna en
   nada y el texto tapaba «Atrás». Sin motivo, el pie sigue siendo una sola fila.
   **El motivo se anuncia** (CONS-15, m-25418619): con un motivo que cambia, el elemento está
   siempre montado como región viva (`role="status"`, `aria-live="polite"`), vacío cuando el paso
   ya es válido y sin ocupar lugar, y el botón principal lo señala con `aria-describedby`. Los
   **cajones usan el mismo pie** (`step_foot(..., in_drawer=True)`), sin «Cancelar»: se sale con
   la ✕. Mientras guarda (`primary_loading`), el botón gira y queda apagado. Un botón principal
   apagado sin motivo hace fallar la prueba (`Qualify/test_step_frame.py`), salvo las excepciones
   anotadas ahí. Queda aparte la tarjeta de Seguimientos (`followups_page.py`): son pasos dentro
   de una tarjeta de la lista, con sus propios botones.
3. Debajo, **«Seguir después»** (ghost): guarda lo que lleva el dueño y lleva a **Inicio** en todos
   los asistentes (N2, decisión del fundador 2026-10-25). Inicio muestra lo que quedó a medias con
   «Seguir».
4. **En el celular (≤ 640 px) la barra inferior de accesos se esconde** mientras el marco está
   montado, y el pie ocupa su lugar. Abajo nunca hay dos islas. Se hace con una clase en
   `.q-ground`, igual que hoy con el teclado (`qualify.css` «Bottom bar»), no con estado de Python.
   Con el teclado abierto, el pie también se aparta.
5. **En escritorio** el pie se pega al borde inferior del panel (`position: sticky; bottom`), como
   `.q-rv-savebar--editing`. No suma superficies de vidrio (§4.3-6).
6. **Con un contenedor de 480 px o menos** (un panel lateral o una ventana partida en una pantalla
   ancha) el pie **se apila como en el celular**: motivo, luego «Atrás» y el botón principal a lo
   ancho, y «Seguir después» debajo. Lo mide el propio pie (`.q-step-slot` es el contenedor de una
   *container query*), no el ancho de la ventana.
7. **El pie y la cabeza no tapan el foco** (WCAG 2.4.11, m-25463539): si con el teclado el foco cae
   bajo el pie o bajo la cabeza, `assets/step-focus.js` desplaza el panel lo justo para que se vea
   (y 12 px más). Solo con el teclado (un clic o un toque no mueven nada) y no si el control ya
   llena todo el espacio libre. El script viene con el pie (`step_foot` y `decision_foot`), así
   que está en toda pantalla que lo tenga, con o sin menú lateral. No se hace con CSS: un
   `scroll-margin` se pierde dentro de una tarjeta con `overflow: hidden`.

**Comportamiento al cambiar de paso.**

- El cuerpo **vuelve arriba**: se desplaza `main.q-panel`, nunca `window`. El foco pasa al `h1` del
  paso nuevo, para que el lector de pantalla anuncie dónde está.
- **Cada paso tiene dirección** (`?paso=N`, escrita con `pushState` y leída en `on_load` y en
  `popstate`). El «atrás» del celular o del navegador retrocede un paso; en el paso 1 sale al
  destino de la cabeza. Nunca saca del módulo (N5).
- **Salir nunca borra.** Lo escrito se conserva en el estado y se retoma al volver (N6).
- **Movimiento:** el cuerpo del paso entra con `q-enter` (§3.3.1), desplazándose 18 px en la dirección del
  avance: desde la derecha al ir adelante, desde la izquierda al volver (`data-dir`). La barra
  avanza con `--q-dur` y `--q-ease`. Con `prefers-reduced-motion` no hay desplazamiento, solo el
  cambio.

**Pie de decisión** (`decision_foot(principal, *otras, reason=…)`, `Qualify/ui/steps.py`,
m-25418622). Para una pantalla que pide **una decisión**, no un paso: la misma isla y la misma
región del motivo que el pie de arriba, sin «Atrás» ni «Seguir después». En el celular, el botón
principal relleno a todo el ancho y debajo las otras dos, en gris y lado a lado (44 px, sin partir
el texto a 360 px); en el computador, una sola fila con las grises primero y la principal al final,
a la derecha. El orden del DOM y del teclado es siempre principal y luego las otras. En el celular
ocupa el lugar de la barra inferior y `--q-bottom-bar-h` sigue su alto (116 px; 140 px con motivo).
Se monta después de `page_body`, para que en el computador se pegue al borde inferior del panel.
`reason` es una sola línea: por qué el botón principal está apagado o, si está encendido, qué va a
usar al aprobar («Usa 10 de tus 40 segundos de video.»; sobre una versión guardada, «Versión
anterior.»).
`in_flow=True` es solo la muestra de `/design`. Primer uso: Revisar publicación (§11.12-h).

**Implementación sugerida (PASOS-2).**

- `step_frame(head, *body, foot)`, `step_head(...)`, `step_foot(...)` y `step_back_button(...)` están
  en `Qualify/ui/steps.py`.
- Una muestra en `/design` → «Flujo por pasos».
- La regla en `test_design_system_guard.py`: ningún asistente arma a mano su «Paso N de M» ni su
  fila «Atrás · Siguiente».
- Los nombres de las funciones los fija `reflex-ui-engineer`; lo que no cambia es la anatomía.
---

## 5. Componentes

Todo en `Qualify/ui/primitives.py` salvo lo indicado. Radix (`rx.button`, `rx.input`, `rx.select`, `rx.table`, `rx.dialog`, `rx.alert_dialog`, `rx.tooltip`, `rx.switch`, `rx.accordion`, `rx.callout`, `rx.segmented_control`, `rx.popover`, `rx.dropdown_menu`, `rx.toast`) se usa **directamente** cuando no hay regla Qualify que encapsular; las primitivas existen solo donde hay una regla. Desde v3, **Radix directo no significa Radix crudo**: el bloque «Liquid Glass: Radix skin» de `assets/qualify.css` redibuja cada componente del kit sobre el selector `.rt-*` que lo renderiza (`.lq-button` → `.rt-Button`, `.lq-field` → `.rt-TextFieldRoot`, `.lq-dialog` → `.rt-BaseDialogContent`…), con los valores del kit y los tokens del puente. **Las semánticas siguen siendo las de Radix** — variantes, `color_scheme`, `size`, foco, Esc, focus trap — sólo cambia el material (§10.9). Las dos excepciones del kit que **no** se adoptan: `rx.skeleton` y `rx.spinner` directos (§5.4).

**Acordeón.** Una sección plegable es `fold` (`more_options` es un botón con su contenido, no un acordeón: no lleva este aspecto); varias secciones de un mismo grupo (los tableros de Pinterest) son `rx.accordion` con `class_name="q-acc"` y `variant="ghost"`. El aspecto del kit lo pone `assets/qualify.css` sobre `.q-fold` y `.q-acc`, sin desenfoque porque se repite en listas; la pantalla no lo redibuja. Reflex nombra las partes `.AccordionItem`, `.AccordionTrigger`, `.AccordionChevron` y `.AccordionContent`, **sin** `rt-`: un selector `.rt-Accordion…` no pinta nada y el guard lo rechaza.

### 5.1 Superficies

| Primitiva | Cuándo | Notas |
|---|---|---|
| `card(*children, padding="1.25rem", interactive=False, **props)` | cualquier bloque delimitado | **material card** (`.q-card`, §3.4): relieve translúcido dentro del panel opaco, hairline `--q-card-edge`, highlight interior, radio 20 px, `ELEV_ISLAND`, **sin blur**. `interactive=True` añade `.q-lift` (sube 2 px, borde `--q-card-edge-hover`, `ELEV_LIFT`) — sólo si al pulsarla pasa algo. Los `props` inline siguen ganando a la clase (`skeleton_card` pasa `background="transparent"`) |
| `stat_card(label, value, tone="accent", hint=None, …)` | una cifra con su etiqueta (§12.6) | tono solo en la cifra; `q-nums`; es una `card` salvo `nested` |
| `summary_row(label, value, action)` · `change_button(name)` | un dato para revisar y cambiar (§12.7) | en el celular el valor va debajo, a lo ancho |
| `kv(label, value, mono=False)` | par etiqueta/valor en un panel de detalle | `mono=True` para ids |
| `fact(label, value, *, size="2", **props)` — m-25464047 | un dato para leer, con la etiqueta arriba y el valor abajo | respeta los saltos de línea; `size="3"` lo destaca; sin valor dice «Sin datos», en gris |
| `table_or_cards(table, cards)` · `card_line(*parts)` — m-25464048 (`ui/overview.py`) | una lista que en el computador es tabla y en el celular, una tarjeta por fila | se dibujan las dos y el CSS muestra una; ninguna tabla se desliza de lado en el celular |
| `copy_button(text, label, copied, **props)` — m-25464049 (`ui/small_actions.py`) | copiar un texto que la persona se lleva a otro lado | el aviso «quedó copiado» es obligatorio; suave, tamaño 2 y 44 px de alto |
| `help_popover(label, text, *, title="¿Cómo lo contamos?")` — m-25464049 (`ui/small_actions.py`) | el «?» que explica en corto una cifra o un nombre | se abre al tocar o con el teclado y cierra con Esc, nunca al pasar el mouse; lo necesario para decidir va escrito en la pantalla |
| `mono(text)` | identificador inline | handles, ids, timestamps |

### 5.2 Estado (la señal)

| Primitiva | Cuándo | Anatomía |
|---|---|---|
| `signal_pill(label, tone)` | **default** para cualquier cosa con ciclo de vida: sentimiento, sync, intento de publicación | punto tono-9 + palabra, badge `soft` `radius=full` |
| `tone_badge(label, tone, icon=None, size="1")` | verdicto a nivel tarjeta o celda que debe escanearse | icono 12px + palabra, `soft` |
| `status_dot(tone)` | solo como parte de otra composición | nunca solo (P1) |
| `sentiment_badge(var, uncertain)` | sentimiento | `positive`/`POS→ok`, `negative`/`NEG→error` y siempre «Negativa · no fiable», `NEU→neutral`; `uncertain` añade «sin certeza» a positiva o neutra, en `neutral` (m-24854496); todo conteo o filtro de negativos dice «no fiable» y va con `tone_notice()`; bajo un total va `NEGATIVE_TOTAL_HINT` y el «Negativos 0» de una publicación va en `neutral`; `""→"Sin analizar"` (QUA-92: pendiente de análisis, nunca se confunde con NEU), resto `neutral` |

Skin del kit (`.lq-badge`): todo `rx.badge` es píldora (radio 999px), peso 650, tracking 0.03em, con el hairline de su propio tono (`soft` → `accent-a5`, `surface` → `accent-a6`; Radix re-mapea `--accent-*` al `color_scheme` del badge, así que el hairline es siempre del tono correcto).

### 5.3 Identidad y etiquetas

| Primitiva | Variante | Cuándo |
|---|---|---|
| `platform_badge(platform)` | `outline` + color de plataforma | plataforma de una cuenta/mención. Acepta `str` o `Var` |
| `tag(label)` | `surface` gris | interés, fuente, scope, tema — metadata, no estado |
| `removable_pill(label, on_remove, icon=None, leading=None, suggested=False)` | `surface` gris con ✕; `suggested=True` → `soft` acento | un valor que el operador cura y puede quitar: un hashtag, una palabra vetada, un archivo subido. `suggested` marca lo que propuso el producto y el operador aún no escribió. Nunca un tono: una pill quitable no es un veredicto |
| `pill_editor(items, draft=, on_draft_change=, on_add=, on_remove=, placeholder=)` | pills + input con Enter / "+" | una lista que se arma de a un valor (listas del Brand Kit: ejemplos, CTAs, palabras vetadas, claims). `on_remove` recibe el índice. Sustituye a los textarea "uno por línea" |
| badge de conteo (`rx.badge(..., variant="soft", color_scheme="gray")`) | `soft` gris | "12" junto al título «Clientes interesados» |

**Tabla de decisión — ¿qué badge?**

| Es… | Usa | Nunca |
|---|---|---|
| un estado que cambia | `signal_pill` / `tone_badge` | `outline`, `solid` |
| quién/qué es (plataforma, entidad) | `platform_badge` (`outline`) | `soft` con tono |
| una categoría/etiqueta libre | `tag` (`surface`) | color de tono |
| la acción principal | `rx.button` `solid` | un badge |

**Isotipo de Qualify** (decidido el 2026-10-12): el icono `radar` de Lucide girado 90°, de modo que la aguja es la cola de una Q.

- Un solo tono, teal, en dos capas: la **Q** (anillo interior, punto central y aguja) en `--accent-11`; las **ondas** (anillo exterior y punto suelto) en `--accent-9` al 45 %. No se le agrega un segundo color.
- En la app se usa `ui.qualify_mark()` (sigue el modo claro u oscuro), nunca `rx.icon("radar")` como marca. Fuera de la app: `assets/qualify-mark.svg` (fondo oscuro), `qualify-mark-light.svg` (fondo claro) y `qualify-icon.svg` (icono con fondo). En los correos va `assets/qualify-icon-email.png`.
- En hexadecimal: sobre fondo oscuro, Q `#0BD8B6` y ondas `#11544d`; sobre fondo claro, Q `#008573` y ondas `#93d5ce`. Las ondas ya traen el 45 % aplicado: no se les baja la opacidad otra vez.
- Es decorativo y va junto a la palabra «Qualify» (`ui.brand_mark()`). Si va solo en un enlace o botón, ese control lleva `aria-label`; en una imagen, `alt="Qualify"`.
- No se gira, no se deforma ni se redibuja. La excepción es la animación de trazo de `ui.loading_spinner` (§5.4).
- A una herramienta externa de diseño se le describe este isotipo; no se le pide uno nuevo.

### 5.4 Feedback y espera

**La regla de espera (fundador, 2026-10-08; D12):** hay dos formas de esperar y no son intercambiables. **Skeleton = carga de contenido, SIEMPRE**: algo se está *leyendo* y va a aparecer en ese sitio — el placeholder tiene la forma de lo que viene. **Spinner = trabajo en curso**: algo se está *haciendo* — scraping, generación, sync, publicación, subida, clonado de voz — y no hay «forma» todavía, hay trabajo; el cargador va junto a la frase que dice qué pasa. Un spinner sobre una lista vacía no dice nada; un skeleton sobre un scraping mentiría. Las dos puertas son `ui.skeleton_card`/`ui.skeleton_rows` y `ui.loading_spinner`; `test_design_system_guard.py` falla el build ante un `rx.skeleton(` o un `rx.spinner(` en una página (§9.1). Un `rx.button(loading=…)` es un prop, no una llamada, y sigue permitido.

| Primitiva / Radix | Cuándo | Cuándo no |
|---|---|---|
| `callout(message, tone="info", icon=None, *, live=True, hide_empty=False)` | feedback **persistente y ubicado**: error de carga en lugar de la lista, error de acción **encima** de la lista (la lista sigue siendo válida), aviso de cuota. El tono puede llegar del estado (`rx.Var`); con `hide_empty=True` no se dibuja mientras no haya mensaje. En claro, el texto va en el paso 12 de su tono (también el neutro), salvo el rojo, en el 11. Material card en su tono (`.rt-CalloutRoot.rt-variant-surface`: radio 16 px, hairline `accent-a6` del tono) | confirmaciones transitorias → `rx.toast` |
| `demo_notice(message)` | contenido de demo/temporal (banda punteada `warn`) | errores |
| `confirm_dialog(title, body, *extra, confirm=, on_confirm=)` | toda confirmación (§6.2). Lámina `lq-dialog` (§5.8). `trigger=` o `open=`, uno de los dos; `cancel=` y `on_cancel=` para la respuesta segura; `tone=` (`accent`, `error`, `warn`); `close_on_confirm=False` para esperar el guardado, con `loading=` | formularios y contenido (`rx.dialog`) |
| `unsaved_dialog(title, description, stay=, discard=, save=, …)` | salir sin guardar: tres respuestas | una pregunta de sí o no (`confirm_dialog`) |
| `rx.tooltip` | aclarar un marcador ("por verificar"). Vidrio **oscuro en los dos temas**, como lo dibuja el kit (`--q-tooltip-fill`) | contenido esencial |
| `empty_state(icon, title, description, action=None, *, compact=False, card=False)` | lista vacía / sin configuración; `card=True` si el aviso está suelto en la página (§12.5) | como error |
| `retry_callout(message, on_retry, *, session_lost=None, loading=False)` | falló una lectura (§12.5.1) | listas vacías; errores que repetir no arregla |
| `refresh_button(on_click, *, label="Actualizar", loading=False, aria_label=None)` | volver a leer lo que ya está en pantalla (§12.5.2) | la acción principal; traer algo nuevo o pagado |
| `skeleton_card(lines=3)` / `skeleton_rows(n, height, width, radius)` | **carga de contenido, SIEMPRE**: una lista, un detalle, un catálogo, un calendario, una vista previa. Shimmer del kit (`.lq-skeleton` → `.rt-Skeleton`: bloque `gray-a3` con una banda de luz que lo cruza cada 1,7 s, radio control) | trabajo en curso → spinner; `rx.skeleton` directo desde una página (guard) |
| `loading_spinner(size="sm"\|"md"\|"lg")` | **trabajo en curso**, junto a la frase que dice qué pasa. También dentro de un botón ocupado (`rx.cond(busy, loading_spinner("sm"), rx.icon(…))`) | contenido que solo está cargando → skeleton; `rx.spinner` crudo (guard) |
| `progress_panel(title, detail, value=None, steps=None, creep_seconds=30)` | espera que **bloquea** el paso (no se puede seguir hasta que termine): análisis de voz, búsqueda de referentes, sugerencia de hashtags. Con `value` (0-100) muestra progreso real; sin él, avanza con el tiempo hasta ~90 % y desaparece al terminar. `steps` son las etapas: la que está en curso es el comentario **encima** de la barra, sin spinner al lado (`progress_step_row`, 2026-10-02). Barra con el skin `lq-progress`: pista hundida `--q-field-fill`, relleno degradado del acento con resplandor. **Es el único loader del Brand Kit** (2026-10-02) | fuera del Brand Kit, una espera corta sin etapas → `loading_spinner`; carga de una lista → skeleton; dentro de un botón o una línea de estado → `loading_spinner("sm")` |
| `progress_total(label, count, value, *, size="3", weight="bold", value_text=None)` — m-25464048 (`ui/overview.py`) | cuánto lleva la persona de un total, **sin bloquear** la pantalla («3 de 4 listos para aprobar»). Nombre a la izquierda, cuenta a la derecha y barra de 8 px; al 100 % la barra se queda, llena y del mismo color. El lector de pantalla lee la cuenta, no el porcentaje. | una espera que bloquea el paso → `progress_panel`; contenido que carga → `skeleton_*` |

Iconos por defecto del callout: `error`/`warn` → `triangle-alert`, `ok` → `check`, `info` → `info`. Un callout de error lleva `role="alert"`; los demás `role="status"`.

`loading_spinner` (`.q-spinner`) es el cargador de la landing (`LiquidLoading` «trace», §3.3.1; antes el anillo del kit): la marca Q dos veces, tenue (`accent-a5`) y en acento (`accent-11`), y el acento corre por los trazos — la Q parte por parte, luego las ondas —, se queda y se vacía; 2,8 s por vuelta. Dentro del botón ocupado del paso a paso los dos tonos pasan a blanco translúcido y `accent-contrast`. Con movimiento reducido, quieto y dibujado entero. Su color sale de las escalas del tema, así que **se adapta solo a claro/oscuro: no existe una variante de tema que elegir**. La única variante real es `size` — `sm` (1.25rem) en línea junto a texto, `md` (2.25rem, por defecto) una espera aislada, `lg` (3.5rem) una espera de panel completo. Demo en vivo: `/design` → «Estados de pantalla».

**Toasts** (`rx.toast`, Sonner): sombra de `lq-toast`, con el radio (8 px) y el fondo opaco de Sonner, cuyas reglas ganan a los 16 px y al `--q-overlay-fill` de `qualify.css`. Con tipo (`success`, `info`, `warning`, `error`), en claro llevan el paso 2 del tono, texto en el paso 12 (el rojo, `tomato-11`) e icono en el paso 11 (el toaster queda fuera de `.radix-themes`, así que allí no existe `--<escala>-ink`); en oscuro, la paleta de Sonner. Sin tipo, blanco o negro. Entran por la esquina inferior derecha con el pop de muelle (`q-pop` desde 0,82, sobre `scale`, que no pelea con el `transform` de Sonner).

### 5.5 Botones (Radix directo, con el skin del kit)

El skin es el `lq-button` del kit sobre `.rt-Button`/`.rt-IconButton`: radio 14 px (10 px en size 1), peso 700 (la medida del icono y el radio los fija el skin, en `assets/qualify.css`, y los vigila `Qualify/test_button_icon_guard.py`), y:

- `solid` (por defecto, acento) = `lq-button--primary`: **degradado del relleno** (`--q-fill` → `--q-fill-hover` a 135°, §10.20-1), highlight interior y sombra teñida `accent-a5`; al hover queda plano en `--q-fill-hover` (solo oscurece), sube 2 px y la sombra crece. **Una** por pantalla — la acción que responde "¿qué hago ahora?".
  - **Letra blanca sobre relleno:** `--q-fill` es el paso 11 en claro y el 8 en oscuro (`assets/qualify.css`), por cada escala de acento. Mínimos medidos con blanco en verde y rojo: 4,56:1 en claro y 4,89:1 en oscuro; al hover sube. Vale para todo lo relleno con texto o visto (chips, días, pasos, casillas, etiquetas `solid`, opción resaltada de listas y menús), nunca el paso 9 o 10. Ámbar, amarillo, lima, menta y celeste, de letra oscura, siguen en el paso 9. Lo vigila `Qualify/test_fill_contrast_guard.py`.
- `soft` / `outline` / `surface` = el botón de **vidrio** (material control: `--q-control-edge` + `--q-control-hi` + `--q-control-shadow`; al hover, borde más marcado y 2 px arriba). `soft`: secundarias (Cancelar) y toda acción que se repite en cada fila o tarjeta de una lista (§10.20-3). `outline`: terciarias.
- `ghost` = `lq-button--ghost`: sin relieve; dentro de tablas/filas y para el toggle de modo.
- Pulsado: `scale(0.975)`. Deshabilitado: sin sombra ni movimiento.
- No disponible pero enfocable: `q-button-off`. Es un `soft`/`outline`/`surface` con `aria-disabled` (nunca el `disabled` nativo, para que el lector de pantalla llegue a su motivo). Lleva los mismos grises que el principal deshabilitado: fondo `gray-a3`, texto `gray-a8`, borde `gray-a5`, sin elevarse al pasar el ratón y con `cursor: not-allowed`. Nunca un acento atenuado con opacidad, que parece activo (m-24993023, «Probar solo la parte 1»).
- Destructiva: nunca `solid` en la pantalla. Abre un `confirm_dialog` con `tone="error"`, y ahí el verbo sí es `solid` tomato (el degradado toma la escala del `color_scheme`). El botón que abre el diálogo va en gris; el rojo sale solo en la confirmación (§12.9-1).
- Tamaños: `2` por defecto; `1` dentro de badges de sesión/filas; `3` para la acción principal y para volver, «Reintentar» y los botones de un diálogo o de un estado vacío. El tamaño no reemplaza el alto de toque (`min_height=T.TAP`, §8).
- Icono: el CSS lo mide, no la pantalla (`rx.icon_button` reescribe el `size` según el tamaño del botón: 12, 24, 36 o 48). Vale para el icono de lucide que es hijo directo del botón, también ocupado (`loading`) y en un enlace con aspecto de botón (`as_child`).
  - Botón de solo icono (`rx.icon_button`): 18 px en todos los tamaños, también size 1.
  - Icono + texto: icono a la izquierda, 18 px (`T.ICON_MD`) en size 2 y 3 y 14 px (`T.ICON_SM`) en size 1.
  - Excepción: el visto (`check`) de una opción elegida con `aria-pressed` va en 14 (§12.3).
  - No toca iconos anidados más adentro (miniaturas, tarjetas dentro de un botón), badges, el spinner ni los glifos de marca.
  - Nunca icono solo sin `aria-label`.
- Radio: `radius="full"` en un botón no hace nada, manda el skin (también en flechas de carrusel y en cerrar sobre una foto). Excepciones: el «+» redondo de `orbit_menu` (`.q-orbit-trigger`) y la fila plana de la lista de audios en tendencia (`.q-trend-row`, radio 0).
- Estados: `loading=Var` en cualquier botón que dispare I/O; `disabled` cuando la precondición no se cumple **y** el motivo está visible cerca.

| Primitiva | Para qué | Regla |
|---|---|---|
| `choice_chip(label, selected=, on_click=, count=None)` | una opción de una palabra que se elige o no (filtros de §12.3, «Sí»/«No») | **un solo botón** que cambia de aspecto (así no se pierde el foco): `soft` gris; elegida, `soft` de acento con visto y `aria-pressed`. Nunca `solid`. La cuenta solo se ve si es mayor que 0 |
| `filter_row(*chips, label=)` | el grupo de `choice_chip` | baja de línea, `role="group"` con nombre. Excepción: en el teléfono, los filtros por tipo del paso «Contenido» de «Programar publicación» (`.q-kind-filters`) van en una sola fila que se desliza, con desvanecido en el borde (m-25434926) |
| `tab_strip(pestañas, value=, on_change=, label=, select_id=, short=)` | listas hermanas de una pantalla (§12.4) | `segmented_control` size 3 si su columna mide 800 px o más; si no, selector a lo ancho con «Estás viendo». `short=True` (dos o tres nombres cortos que caben en 320 px): siempre segmentos a lo ancho, sin selector ni `select_id` |
| `filter_select(label, *opciones, select_id=, value=, on_change=)` | un filtro de seis opciones o más | etiqueta visible en la misma línea que el selector; `stacked=True` la pone arriba, `popper=True` para un selector dentro de un cajón y `menu_class=` para su menú |
| `clear_filters_button(on_click)` | «Quitar filtros» | `ghost` gris; la pantalla decide cuándo se ve |
| `filters_button(count, on_click)` | «Filtros», con varios grupos en un panel | con filtros activos, `soft` de acento y la cuenta |
| `fold(title, content)` | una sección plegada | el título puede ser un componente (nombre y cuenta). `default_open=` se lee al montar; `open=` y `on_open_change=` la controla el estado. Lo cerrado no se monta |
| `step_foot(…)` | el pie de un paso (§4.5) | además de lo de §4.5: `primary_icon=`, `primary_props=`, `back_label=`, `back_disabled=`, `above=` (un aviso sobre los botones) y `secondary=` (texto, evento) |
| `step_back_button(on_click, label="Atrás")` | «Atrás» de un paso que dibuja su propia fila de botones | `soft` gris, 44 px |

### 5.6 Formularios (Radix directo, con el skin del kit)

- Campos, text areas y el trigger del select tienen el look `lq-field`: un **pozo de vidrio hundido** (`--q-field-fill`, radio 12 px, hairline interior) que se aclara al foco con el borde de foco de los campos (`--q-field-ring`, §8) y un halo `accent-a3` de 4 px. El switch encendido es un degradado del acento con el pulgar flotando (`lq-switch`); el segmented control, una pista hundida con una pestaña de vidrio (`lq-segmented`, radio 15/11 px) — sustituye a cualquier `q-flow-switch` casero.
- **Menú de fuentes del generador (`.q-source-seg`, m-24985141):** el mismo `lq-segmented` con ícono lucide y nombre («Tus productos · Tu Galería · Subir · Publicaciones · Inspiración»). Regla de ancho: nunca scroll lateral ni texto cortado. La pista toma el ancho de su fila y cada opción el de su contenido (nunca `min-width: max-content`); la opción elegida muestra ícono y nombre y las demás solo el ícono, con su nombre en `aria-label` y `title`. Así caben las cinco en un celular de 375 px y en el drawer de 512 px. Como el indicador deslizante de Radix supone columnas iguales, se oculta y la opción elegida lleva la misma pestaña de vidrio. 44 px de alto; flechas, `aria-checked` y foco de Radix.
- **Fotos por categoría en el generador (m-24985141):** Producto · Fondo · Estilo, la lista única del Clip, el Avatar y la Imagen, y el Carrusel diapositiva por diapositiva — ver [ux-fotos-por-categoria.md](ux-fotos-por-categoria.md).
- **Avatar y fila de avatares (`.q-avatar-stack` sobre `rx.avatar`, m-24985141):** el `lq-avatar`/`lq-avatar-stack` del kit traído al skin (regla §9.1-8): 38 px, redondo, borde claro de 2 px, degradado del acento detrás de una foto que falta, iniciales en negrita de 0.8rem; en la fila cada uno se monta un tercio del diámetro (13 px) sobre el anterior, más que los 10 px del kit, que casi no se notaban; el borde de 2 px separa una burbuja de la otra. Uso: la fila «Producto» del panel del generador. Las burbujas muestran todas las referencias elegidas (fotos del producto, inspiración, videos con su póster o «▶», audios con «♪», lo subido, la Galería y las publicaciones) y solo caen a las fotos del producto elegido si no hay ninguna: hasta 4, o 3 y una «+N» que se lee «y N referencias más»; el grupo se lee «N referencias elegidas». Modo angosto (`.q-cr-product-chip` es un contenedor; ≤ 300 px, la columna izquierda de escritorio, unos 214 px): 2 burbujas de 24 px y su «+N», que cuenta todo lo oculto; el nombre en una línea con «…» y el nombre completo en `title`; el botón solo con su ícono, de 44×44, con `aria-label` y `title`. La fila nunca baja de línea ni se monta: el nombre se encoge (`flex: 1 1 0`, `min-width: 0`) y las burbujas y el botón no. **Segundo uso (m-25142725, plegar, Deivid 2026-11-30):** las filas cortas plegadas «Para la IA» de la línea de tiempo (§5.10.1), una por parte con IA, usan la misma pila con la misma regla (hasta 4, o 3 y «+N»; las fotos del producto cuentan una por una); lo que la IA no usa va primero con borde punteado `--amber-9` (`data-off`). En una fila de menos de 10 rem, una burbuja y «+N» del resto (`.q-avatar-more--narrow`), como el modo angosto de la fila del producto.
- **Un valor en una escala: `ui.slider`** (el `lq-range` del kit): pista de 5 px en degradado del acento, pulgar de 18 px con borde claro de 3 px; fila de 24 px y, en el teléfono o con pantalla táctil, 44 px solo en el pulgar, con margen para no pisar a los vecinos (Radix cambia el valor al tocar: una banda alta lo cambiaría al desplazarse). En el teléfono (`pointer: coarse`) solo el pulgar toma el dedo: deslizar sobre la pista desplaza la página y tocarla ya no salta al punto. El nombre accesible es obligatorio (`aria_label`): Radix no lo pasa al pulgar y `assets/slider-name.js` lo copia. Con `default_value` + `key` si el arrastre no debe esperar al servidor.
- Etiqueta visible encima (`rx.text size=2 weight=medium`), ayuda debajo en `size=1 TEXT_MUTED`. Placeholder = ejemplo, no etiqueta (excepción documentada: `/login` y `/registro`, donde interferir con el autocompletado del navegador está prohibido por el fallo firmado §6.1 — allí el placeholder es la etiqueta y así se queda).
- Cantidades enteras pequeñas con un límite claro (semanas de una repetición, 1 a 12): `quantity_stepper` («− N +», botones de 44 px con nombre de lo que cambian; en el límite quedan `aria-disabled`, sin perder el foco). El dinero y las cifras exactas siguen en campos de texto.
- `name`, `type` y `required` nativos: el navegador valida y autocompleta.
- Error de envío en `callout("error")` **encima del formulario**, no como toast.
- Selects para elegir entre entidades del tenant (cuentas conectadas); switches para monitorear/activar; búsquedas con `rx.input.slot(rx.icon("search"))`.

### 5.7 Tablas y listas

- `rx.table.root(variant="surface")` lleva el look `lq-table`: el marco es **material card** (radio 16 px, `--q-card-fill`, hairline y highlight), las cabeceras van en mayúsculas pequeñas y tenues (0.7rem, 750, tracking 0.08em, `gray-11`) y cada fila tiene un susurro de hover (`gray-a2`). Cabeceras en sentence case en el código — el skin las pone en mayúsculas.
- Numéricas alineadas a la derecha y con `q-nums`. Identidad en la primera o segunda columna (`platform_badge`, `mono` para handles); estado con `signal_pill`.
- Texto largo (captions) truncado con `text_overflow="ellipsis"` a un `max_width` fijo.
- Envolver en `rx.box(overflow_x="auto")`.

### 5.8 Overlays y flujos por pasos: `drawer`, `stepper`, diálogos (QUA-118)

Todo lo que flota sobre la página es material **island** (§3.4) y lleva el skin del kit: popover, dropdown, hover card y la lista del select son `lq-glass` (radio 20 px, `--q-overlay-fill`, blur 28 px, `ELEV_LIFT`); diálogo y alert dialog son la **lámina `lq-dialog`** (radio 24 px, `--q-dialog-fill`, blur 30 px, `ELEV_OVERLAY`) sobre un fondo oscurecido y desenfocado 8 px (`.rt-BaseDialogOverlay`).

| Primitiva | Cuándo | Notas |
|---|---|---|
| `drawer(*children, open=, on_open_change=, title=, description=None, footer=None, width="32rem", icon=None, side="right")` | un flujo más largo que un diálogo, que el operador recorre sin perder la pantalla de fondo: la asignación del Planificador | **la misma lámina `lq-dialog`** pegada al **borde derecho** (`.q-drawer`: `--q-dialog-fill`, hairline a la izquierda, `ELEV_OVERLAY`), ancho fijo en escritorio y **pantalla completa en móvil**; construido sobre `rx.dialog`, así Esc, el clic en el fondo, el focus trap y el ARIA vienen de Radix; el cuerpo se desplaza, título y pie quedan fijos (el pie es transparente: la lámina ya es el fondo). Uno a la vez, nunca anidado. Con `icon`, la cabecera lleva un glifo de acento antes del título. `side="bottom"`: la hoja desde abajo (variante descrita bajo esta tabla) |
| `stepper(labels, current=, completed=, on_select=None, icons=None)` | la cabecera de ese flujo: los pasos en orden | check lleno = completado (clicable con `on_select`, para volver a corregir); anillo = actual (nunca con check, aunque ya esté completado); número = aún no alcanzado (nunca clicable, así nada se confirma con un paso incompleto). El check y el paso actual con glifo llevan el degradado del acento. Etiquetas estáticas, estado dinámico. En móvil (y dentro del drawer) solo se lee la etiqueta del paso actual. Con `icons` (un glifo por paso) el paso no alcanzado muestra su glifo en lugar del número — el Planificador lo usa así |

**Variante `drawer(..., side="bottom")` — la hoja desde abajo (RF-02 m-25119460, RF-13 m-25120327).** La misma lámina `lq-dialog` del `drawer`, que sube desde el borde inferior: ancho completo, tan alta como su contenido (85 % de la pantalla como máximo), redondeada arriba (`.q-drawer--bottom`). Es una **variante**, no un componente nuevo: el comportamiento (Esc, fondo, focus trap, ARIA) es el del `drawer`; solo cambia el borde. Se justifica por la regla §9.1-8: el kit no trae una hoja, pero sí el diálogo que la hace, y la usan dos piezas de «Ideas para tus reels» (la hoja «Filtros» del teléfono y «Tus competidores» en el teléfono). Uso: una elección corta que se abre desde un chip en el teléfono. Al cerrarse (Esc, fondo, «Cerrar», «Listo» o una elección), el foco vuelve al botón que la abrió (`on_close_auto_focus` con un script que lo enfoca). **Solo el cuerpo hace scroll** (Deivid, prueba en vivo 2026-11-27): la columna de la primitiva —cabeza, cuerpo y pie— está acotada por el panel (`.rt-DialogContent.q-drawer > .rt-Flex { flex: 1 1 auto; min-height: 0 }`). La cabeza y el pie no se encogen, así que en la hoja (alto `auto`, 85dvh como máximo) el cuerpo hace scroll y el pie queda siempre a la vista. Demo: `/design` → «Hoja desde abajo».

**La barra de filtros de «Ideas para tus reels» (RF-13).** Una sola regla propia, de layout: la *container query* de abajo. Se retiraron los `.q-rf-*`, y el precedente de un contenedor con modo angosto es `.q-cr-product-chip` (§5.6): todo es Radix con el skin y las primitivas de arriba.

- **Cada filtro es un chip de una palabra** (`rx.button` del skin, `size="2"`, 44 px de alto; `surface` sin filtrar y `soft`, con lavado de acento, cuando filtra). Sin filtro muestra el nombre corto (`CHIP_LABELS`: «Canal», «Cuenta», «Duración», «País»). Con filtro muestra su valor: «Instagram», «2 cuentas», el lugar en «País» («Colombia», «Cúcuta»), y los valores cortos de `CHIP_VALUES` para Duración: «< 15 s», «15–30 s», «30–60 s» o «> 60 s». No hay chip «Tipo» (Deivid, 2026-11-27): el **botón de lado** cambia entre los reels de las cuentas que inspiran (con eso abre siempre la pantalla) y los de los competidores, sin mezclarlos nunca. Su texto dice adónde va («Competidores» / «Inspiraciones»); en el lado de los competidores queda `soft`. Su nombre accesible dice la acción completa y contiene el texto visible. No lleva `aria-pressed`, porque su texto cambia. Las dos palabras ocupan la misma celda de una grilla (`.q-reels-side`) y la que no se ve queda invisible: así el botón mide lo mismo en los dos estados y la barra no salta. «Cuenta» solo ofrece las cuentas del lado que se ve. El botón ya no abre «Tus competidores»: ese panel está en «Negocios parecidos al tuyo» (m-25142823, `Qualify/competitors_panel.py`), una línea bajo el tablero con «Elegir competidores», que abre el mismo `drawer` (desde abajo en el teléfono, desde la derecha en una ventana más ancha). El nombre accesible y `title` llevan las palabras largas y **siempre contienen la palabra visible** (WCAG 2.5.3, `phone_chip`): «Duración: < 15 s (menos de 15 segundos)». Los popovers y la hoja conservan los textos largos.
- **Qué fila se ve depende del ancho de la BARRA, no de la ventana** (una *container query*): `.q-reels-bar` (`container-type: inline-size`, en `assets/qualify-creative.css`) muestra la fila de chips (`.q-reels-bar__wide`) desde 780 px de barra (la cuenta está en el comentario de la regla y deja lugar para «Descubrir cuentas nuevas»), y por debajo la barra angosta (`.q-reels-bar__narrow`). Es la única regla propia de la barra, sin colores. Hizo falta porque a 768 y a 1024 px la barra lateral y la columna «¿Qué creamos?» dejan la barra en unos 376 px, y con un corte por ventana «Competidores» quedaba solo (Deivid, 2026-11-26).
- **Barra ancha (780 px o más): una sola línea que ocupa todo el ancho de la barra** y nunca pasa de línea, así que ningún chip queda solo. Los filtros (Canal, Cuenta, Duración y País) se reparten el ancho que sobra (`flex: 1 1 auto`, mínimo 5,5 rem): el que tiene el valor más largo recibe más, así un valor elegido no se corta si hay lugar y, como un select, llevan la palabra a la izquierda y la flecha a la derecha (`justify-content: space-between`). Después van el botón de lado con su ancho natural, «Buscar reels nuevos» (ícono `radar`) y, al final, «Quitar filtros» (con un filtro activo) como botón de solo ícono de 44 px (`rotate-ccw`, «Quitar filtros» en `aria-label` y `title`). El gap es `spacing="3"` (12 px). A 780 px cabe la fila con un lugar «largo» en «País» (≈ 714 px de contenido) y queda lugar para un botón de ícono «Descubrir cuentas nuevas» junto al botón de lado (lo pone otra rama). Las palabras de «Buscar reels nuevos» aparecen desde 920 px. Cada chip abre un `rx.popover` (vidrio `lq-glass`; Esc devuelve el foco al chip). **«País»** (RF-02b, Deivid 2026-11-27) ofrece «Todos», «Tu país» (el país del negocio, `tenants.country`, con su nombre debajo) y «Locales» (las cuentas vistas en búsquedas que nombran la ciudad del negocio —`connect.city` del Brand Kit—, con la ciudad debajo). Cada opción aparece solo si el negocio tiene ese dato. Sin país ni ciudad, no hay chip «País».
- **Barra angosta (menos de 780 px: teléfonos, tablets y paneles angostos): una sola línea con dos botones del mismo ancho** (`flex: 1 1 0`). «Filtros» (`sliders-horizontal`) muestra « · N» con N filtros activos y su nombre accesible lo dice («Filtros: 2 activos»). El segundo es el botón de lado («Competidores» / «Inspiraciones»). El tercero es el ícono de búsqueda (RF-14). «Filtros» abre **un solo panel** —en el teléfono (ventana de 640 px o menos, `matchMedia` al tocar) es la hoja desde abajo; en una ventana más ancha entra desde la derecha, como «Tus competidores» (RF-02b, opción C; dos `drawer`, uno abierto)— con los grupos (Canal, Cuenta —varias, del lado que se ve—, Duración y País), cada uno con su título y con las mismas filas de opción. Cada elección aplica al momento y la hoja sigue abierta; si es larga, se desplaza por dentro. En el pie van «Quitar filtros» (solo con algún filtro activo) y «Listo». Al cerrarse, el foco vuelve a «Filtros». Ningún texto se parte y no hay desplazamiento lateral (Deivid, 2026-11-26; reemplaza a los chips en varias líneas).
- **Fila de opción:** un `rx.button` `ghost` gris de 44 px con `role="radio"` o `role="checkbox"` y `aria-checked`. Su marca siempre se dibuja con un ícono lucide y los tokens: anillo vacío (`circle`) o lleno (`circle-dot`) en las opciones de una sola elección, y casilla vacía (`square`) o marcada (`square-check`) en las de varias («Cuenta», «Tus competidores»). Elegida, la marca va en `accent-11` y el texto en `medium`; sin elegir, la marca va en `TEXT_MUTED`. Es la receta `lq-check` / `lq-radio` del kit, sin `<input>` nativo, para no anidar un control dentro de otro. No es una primitiva: la usa una sola pantalla.
- Detrás de los filtros, un panel suave del sistema: `T.CARD_BG` (gris 2, funciona en claro y en oscuro), con el radio de tarjeta y 0,5 rem de padding. Nunca el recuadro oscuro que se quitó, y sin posición fija.
- Los textos que no caben terminan en «…» con `white-space: nowrap`, `overflow: hidden` y `text-overflow: ellipsis` escritos uno por uno: el prop `truncate` de Radix llega a Reflex 0.10 como CSS inválido y dejaba el valor partido letra por letra.

Reglas del flujo (Planificador, referencia): un paso solo se abandona cuando es válido y el motivo se lee junto a «Siguiente»; el paso de confirmación es donde aterriza la respuesta del servicio (`callout("error")` encima del botón); un rechazo no deja nada a medias. Demo en vivo: `/design` → «Flujo por pasos».

### 5.9 Elegir, subir, mostrar, conversar (2026-10-09)

Cuatro recetas que los lotes de la migración Liquid Glass repetían en dos o más pantallas y que el kit también trae — las dos condiciones del plan (§0) para admitir una primitiva. El fundador las aprobó el 2026-10-09; desde entonces son la única puerta a su material (`assets/qualify.css`, «Shared primitives») y las hojas de dominio ya no llevan sus propias versiones (`q-cr-option`, `q-choice` de tarjeta, `q-pick-card`, `q-inbox-thumb`, `q-catalog-thumb`, `q-trend-thumb`, `q-brand-avatar`, `q-cr-dropzone`, `q-inbox-reply`).

| Primitiva | Cuándo | Anatomía y reglas |
|---|---|---|
| `choice_card(*children, selected=, on_select=, role="radio"\|"checkbox", disabled=False, padding=…)` | una opción que se elige entre varias (tipo de pieza, producto del catálogo, look del avatar, receta, plan del Brand Kit) | **un `<button>` real** con la tarjeta como cuerpo (§8: nunca `rx.box` + `on_click`); material card; elegida = anillo de 2 px del acento + lavado + halo (`.q-choice-card--on`, gana al hover); `disabled` = punteada y quieta, con el motivo en los hijos; el estado también va en `aria-checked`. `choice_card_check()` pone el check sólido del kit en la esquina de la elegida cuando el anillo solo sería poco (P1). `choice_card_number(label)` pone, en su lugar, el puesto de la elegida en un orden (1, 2, 3…; el carrusel de productos de los anuncios): disco sólido `--accent-12` con texto `--accent-1` y halo, legible sobre fotos claras y oscuras; `aria-hidden`, porque el `aria_label` de la tarjeta dice el puesto (m-25114606). Los chips-píldora del Planificador (`.q-choice`, `qualify-planner.css`) son otra cosa y siguen allí |
| `dropzone(*children, upload_id=, on_drop=, accept=, max_files=, multiple=, variant="zone"\|"compact"\|"tile"\|"bare", tile_size=…)` | **toda** subida de archivos | `rx.upload.root` vestido con el campo hundido y punteado del kit (`.q-dropzone`), acento al pasar un archivo o llegar con teclado. `zone` = el prompt grande del estado vacío; `compact` = pozo pequeño en un formulario; `tile` = cuadrado en una grilla de medios (`tile_size`); `bare` = sin material, los hijos son el look (un botón, una loseta entera). **El guard prohíbe `rx.upload`/`rx.upload.root` en las páginas**: el `rx.upload` estilizado pinta un borde punteado inline que ninguna clase puede sobreescribir — esa es la trampa que esconde |
| `media_thumb(src, size="72px", width=, height=, round=False, icon="image", icon_size=, alt="", fit="cover", has=…)` | la foto de un Reel, un producto, un video trending, un referente; el avatar de una cuenta | la imagen en el marco del sistema (`.q-thumb`: material control, hairline, radio control) o, si no hay, el mismo marco con `icon` — una lista nunca muestra un hueco ni el glifo de imagen rota. `round=True` es el avatar (`lq-avatar`). `size` cuadra; `width`/`height` lo sobreescriben (`height` solo + `width="100%"` = la foto arriba de una tarjeta). `has` sustituye la prueba `src != ""` cuando el VM ya lo sabe. `alt=""` por defecto (decorativa junto a su propio título) |
| `chat_bubble(*children, direction="out"\|"in", meta=None)` | un mensaje de una conversación: el borrador de respuesta del inbox hoy; los DMs de 4-B mañana | la burbuja del kit: `out` = lo que decimos (lavado del acento, cola abajo a la izquierda), `in` = lo que dijeron (material control, cola abajo a la derecha); `meta` (hora, estado) va dentro, debajo del texto |
| `choice_card_body(title, detail=None, *, selected=)` — m-25463198 | el contenido habitual de una `choice_card` | título (size 3, medium), detalle apagado solo si no está vacío y `choice_card_check()` a la derecha de la elegida. El lugar del visto está siempre reservado: elegir no mueve ni reparte de nuevo el texto |
| `choice_group(*children, aria_label=\|aria_labelledby=, …)` — m-25463215 | `choice_card` con `role="radio"` de las que se elige una, **solo si elegir no guarda, paga, envía, navega ni pisa un texto** (las flechas eligen) | el radiogroup sin aspecto propio (un `rx.vstack`, `spacing="2"`, ancho completo) con el teclado de un grupo de radio (`assets/choice-radio.js`): una sola parada de Tab; flechas, Inicio y Fin mueven y eligen, dando la vuelta; salta las `disabled` y una `aria-disabled` toma el foco sin elegirse. Cada tarjeta pasa `tab_index`: 0 la elegida (o la primera disponible si no hay), -1 las demás |
| `switch_row(label, *, checked=, on_change=, help=None, disabled=False, disabled_reason=None, aria_label=None, **switch_props)` — m-25463198 | un ajuste de encendido y apagado con su texto | texto a la izquierda (medium, ayuda apagada debajo) e interruptor size 2 a la derecha, centrados. Toda la fila es un `<label>` de 44 px como mínimo y cambia una sola vez por toque. Apagada con motivo, el motivo reemplaza la ayuda, en gris legible y sin cursor de mano. El nombre accesible es `aria_label` o el texto; ayuda y motivo van en `aria-describedby`, y por eso piden un `id` (dentro de `rx.foreach`, uno distinto por fila). En una tarjeta ancha se limita con `max_width=T.SETTING_MAX` en la caja que la envuelve, para que el interruptor no quede lejos de su texto |
| `check_row(label, *, checked=, on_change=, disabled=False, **checkbox_props)` — m-25463198 | una casilla con su texto | un `<label>` de 44 px como mínimo con el `rx.checkbox` a su tamaño (el aro de foco rodea solo la caja): toda la fila a lo ancho se toca y la caja queda centrada con su texto. No cambia las demás casillas |
| `sort_handle(label, on_key, *, key=, lifted=False)` (+ `DragCard`) — fundador 2026-11-06 | el asa de una fila que el dueño ordena: categorías y productos en «Ordenar tu menú» (m-24955643), las respuestas del menú de WhatsApp (m-24955644) | la fila es un `DragCard` (`class_name="q-rank-card"`, `data-rank-key`, `data-rank-group` = lo que intercambia lugares) movido por `assets/rank-drag.js`; el asa (`.q-sort-handle`, `grip-vertical` 44 × 44, `SortHandle`: un `<button>` con `on_key_down`) levanta la fila al instante con el dedo o el ratón, y desde el teclado: **Espacio** levanta y suelta, **↑/↓** mueven, **Escape** la deja donde estaba (`aria-pressed` mientras está levantada; un `aria-live` dice la posición). `label` = «Mover «Shawarmas», posición 3 de 5»; `key` (`data-sort-key`) devuelve el foco al asa tras cada movimiento. **Nunca solo el asa:** la fila lleva también el «⋯» con «Primero · Subir uno · Bajar uno · Último · Mover a la posición…» (§8) |
| `orbit_menu(label, items, *, disabled=False, icon="plus", direction="up", described_by="")` con `OrbitItem(key, icon, text, on_select, disabled=False)` — fundador 2026-11-06 (m-24955785) | el «+» del cuadro de respuesta de Chats de WhatsApp: «Enviar algo al cliente» → Tus productos · Tu menú · Formas de pago · Tus piezas · Foto del celular | el gesto Orbit del kit **redibujado** sobre nuestros tokens (`liquidos.css` no se carga): botón redondo de 44 px cuyo «+» gira 45° a «×» (`T.SPRING`, `--q-dur`; pulsado `scale(0.92)`) y una **columna** de píldoras (círculo de icono de 44 px + texto, 8 px de separación) con el material flotante, que suben 12 px una tras otra cada 30 ms. `rx.menu` (Radix DropdownMenu): `side="top"`, `align="start"`, sin dar vuelta, a 8 px del botón — nunca tapa lo de abajo; teclado y `aria-*` de Radix. `prefers-reduced-motion`: el «×» sin giro y las píldoras solo aparecen. **Reglas:** (1) en el cuadro de respuesta de Chats de WhatsApp y en «Agregar» de la línea de tiempo del editor (Deivid, 2026-11-14, ED-00b; otra pantalla, visto bueno del fundador); (2) 2 a 7 opciones (m-25112921: «Agregar» suma «Avatar»; `ORBIT_MAX_ITEMS`); una opción puede llevar una nota corta tras su texto (`OrbitItem(..., note=...)`, p. ej. «Avatar · Pronto» con los interruptores apagados; entra en el nombre accesible); (3) icono **y** texto de 16 caracteres como máximo (la primitiva lo exige); (4) una opción abre un flujo, nunca envía ni publica; (5) fuera de sus condiciones no se dibuja (no se deshabilita); dos excepciones: (a) «Avatar · Pronto» de «Agregar» mientras los interruptores del avatar están apagados (m-25112921, Deivid P1=B): se ve apagada y su nombre accesible lo dice completo (`OrbitItem(..., note="Pronto")`); (b) «Foto o video» de «Agregar» con 8 fotos o videos en la línea de tiempo (ED-12, m-25029107): se ve apagada (`OrbitItem(..., disabled=...)`: píldora de fondo sólido `--gray-3`, borde `--gray-a6`, texto `--gray-11`, sin transparencia, cursor «no permitido») y el motivo, «Tu video ya tiene 8 fotos o videos. Quita una para agregar otra.», va en su propia línea encima del «+», nunca al lado (las opciones se abren encima), con un `id` que el «+» nombra en `aria-describedby` mientras lo dice (`described_by=`, opcional). `data-orbit-key` en cada opción; al cerrar el flujo, el foco vuelve al «+» (`ORBIT_FOCUS_SCRIPT`) |
| `expandable_text(text, *, expanded, on_toggle, lines=2, min_chars=60, id=None, size="1", color=T.TEXT_STRONG)` — Deivid 2026-11-10 (m-24921079) | un texto que se corta a `lines` líneas y el dueño despliega cuando quiere: la descripción de cada parte en «Orden del clip» | `Qualify/ui/expandable_text.py`; recorte CSS `.q-expandable--cut`; «Ver más»/«Ver menos» es un `<button>` de ≥ 44 px con `aria-expanded` (+ `aria-controls` con `id`), sin hover ni `title`, y su toque no inicia un arrastre; el botón solo aparece si el texto pasa de `min_chars` caracteres (Reflex no mide el recorte); el estado lo guarda quien lo usa, por una clave estable del ítem, nunca su posición |
| `clip_player(poster, *, src=, label=, pause_label=, start="", end="", broken_text="", key=None, framed=False, small=False, renew=False, sound_on=False)` + `clip_player_script()`, `clip_player_notice()`, `clip_player_renew(evento)` (`Qualify/ui/clip_player.py`, `assets/clip-player.js`) — m-24992893 / m-24992894, 2026-11-10 | ver un pedazo de video **en el mismo cuadro** de su imagen, sin salir del paso: la escena de cada parte del reel en «Orden del clip» (paso 2) y la vista previa de las partes «Para revisar» / «Lista» en «Creando tus partes» | la imagen (componente o URL; sin URL, el glifo de película) con un ▶ redondo al centro (3rem; `small` = 2rem con blanco de 44 px). Tocar ▶ reproduce **mudo** en el mismo marco, que nunca crece ni se mueve; mientras carga, la imagen sigue y el ▶ se atenúa y late (otro toque cancela): el video solo la tapa cuando de verdad reproduce. Video e imagen llenan el marco igual (`object-fit: cover`), así el video aparece donde estaba la escena; la marca de pausa se ve el primer segundo (en el teléfono no hay puntero); abajo a la derecha, el sonido (`aria-pressed`, «Activar sonido»); tocar el video lo pausa y vuelve la imagen con ▶. Con `start`/`end` (y `#t=start,end` en `src`) reproduce solo ese tramo y se detiene al final, sin bucle: **un solo archivo**, saltos por tramo. El `<video>` no descarga nada hasta ▶ (`preload="none"`, la dirección viaja en `data-clip-src`): un sondeo del servidor que vuelve a pintar la fila no reinicia lo que se ve; `key` = el id estable de la fila. Un solo video sonando en la página (también «Tu video completo»); se detiene si su imagen se oculta (filas plegadas) o empieza un arrastre (`slide-drag.js` nunca levanta una tarjeta desde un botón); ←/→ sobre sus botones no mueven la tarjeta. Si el archivo ya no está: vuelve la imagen **sin** ▶ en todos los cuadros de ese archivo y, con `broken_text`, se escribe una vez por archivo en el `clip_player_notice()` más cercano (texto visible bajo la lista, `role="status"`); sin aviso en la pantalla, solo lo oye el lector de pantalla. Con `renew` (rutas `/r2media` de vida corta) el primer error no rompe: pulsa el `clip_player_renew(evento)` más cercano, la pantalla relee sus rutas y el clip vuelve a reproducir cuando cambia su `data-clip-src`; un segundo error sí lo rompe. Nada solo-hover: ▶ y el sonido siempre visibles cuando aplican; la marca de pausa aparece con el puntero o el foco. Monta `clip_player_script()` una vez por pantalla. `framed` = el marco `.q-thumb`. `sound_on=True` (m-25143472, «Escuchar» el sonido de una publicación en «Mostrar a la IA» › «Audio») dibuja el botón de sonido ya encendido (`aria-pressed="true"`): ▶ reproduce **con sonido**; esa pantalla esconde el botón de sonido por CSS. **Demo en `/design`: pendiente** (necesita un video de muestra servido por la app) |
| `edit_preview(*, src, video_key, poster, start, end, speed, rate, rotate, text, place, text_long, text_layout, effect_srcs, focus, play_nonce, known, remote, pending, on_duration, on_resolve, undo, undo_on, …)` + `edit_preview_script()` (`Qualify/ui/edit_preview.py`, `assets/edit-preview.js`) — ED-01 m-25026605, 2026-11-14. **Patrón nuevo, pendiente de firma (ED-00)**; la línea de tiempo que va debajo y comparte su reloj: §5.10 (ED-00b), y la secuencia de varios tramos y fotos: ED-01b | la vista previa en vivo y gratis del editor «Arma tu video» (paso 1 del Clip): cómo va quedando el video antes de crear | un cuadro 9:16 con el `<video>` del dueño que repite **solo su tramo** (vuelve al inicio, en bucle), girado con `rotate()` (a 90/270 el video se acomoda con los lados cambiados para seguir llenando el 9:16), recortado con `object-fit: cover` centrado y a `playbackRate` = velocidad (tope ×16; más arriba la pantalla dice que se ve más lento). Encima, el texto del dueño con el diseño `scrim` del catálogo de #674 (`layer_spec/catalog_v1.json`: blanco, sin contorno ni sombra de letra, sobre degradado negro, dentro de la zona segura 9:16 y 270–1536) y los efectos como `<video>` mudos en bucle con `mix-blend-mode: screen` (solo si su archivo existe). Un solo sonido; ▶/❚❚ y el sonido (`aria-pressed`) del kit del `clip_player`. Debajo, en la zona fija, «{t} de {total} · Así va quedando» (el tiempo lo escribe el script) o, mientras hay un cambio, la línea con «Deshacer» (sin temporizador, WCAG 2.2.1); un video de R2 se reproduce por `/r2media/{token}`, que la pantalla emite cuando el script pulsa un botón oculto (`pending` → `on_resolve`); si no se puede, lo dice con su texto, y «No pudimos mostrar…» queda solo para un error real (`role="status"`). El script informa largo y tamaño en cada `loadedmetadata` por un botón oculto, y un error (o 15 s sin largo) como largo negativo: es lo único que el servidor sabe del navegador. Nada se decodifica en Reflex ni en el servidor. Dónde va en la pantalla lo decide quien lo monta («Arma tu video», ED-02, detrás de `QUALIFY_CLIP_EDITOR`). **Demo en `/design`: pendiente** |

Las tres piezas de formulario (`choice_card_body`, `switch_row`, `check_row`) tienen sus ejemplos en `/design`, junto a los campos. Otras pantallas todavía arman esa fila a mano: se pasan por partes.

Demo en vivo: `/design` → «Elegir, subir, mostrar, conversar».

### 5.10 Línea de tiempo (ED-00b, patrón firmado con el ADR 50)

> **Estado:** **firmado.** Deivid firmó el ADR 50 el 2026-11-20
> (`docs/adr-50-video-efectos-por-pasos.md` §1.7, §2.2 D-E3 y D-E6, §2.3 D-T1…D-T6 y D9), y con
> él este patrón tal como quedó en `main`. Lo propuso ux-designer el 2026-11-14 a pedido de
> Deivid (m-25029104; «Escritorio y celular adaptado (Recomendado)») y se construyó en ED-10
> (#739), ED-03 (#743), ED-04 (#759) y el cuadro por bloque de m-25026650 (#761). Reemplaza la
> D-E3 firmada el 2026-11-13 («solo en escritorio y solo para mirar»). Código:
> `Qualify/ui/timeline.py` y `Qualify/ui/timeline_vm.py` (el componente), y
> `Qualify/clip_editor_view.py` y `Qualify/clip_editor_vm.py` (la pantalla que lo monta).

**Para qué.** Que el dueño arme su video **tocando el video mismo**: ve las partes en orden, toca
una y la cambia ahí, sin elegir herramientas. Es el corazón de **«Arma tu video»**, el paso 1 del
Clip, dentro del marco de §4.5. La pantalla está detrás de `QUALIFY_CLIP_EDITOR`, que está
apagado en producción (ADR 50 §6.1 #13).

**Anatomía** (de arriba abajo, ADR 50 §1.7):

```
 ┌───────── vista previa en secuencia (edit_preview, §5.9) ─────────┐
 0:03   0:04   0:05 │ 0:06   0:07      ← regla de segundos
 ▣▣ Video 1 ▣▣▣◀▌╔══│══ Video 2 ══╗▐▶  ← «Fotos y videos» (56 px); elegido: borde + 2 tiradores
 Aa «2×1 hoy» ══════│═════╗            ← «Textos» (44 px)
 ░░░░ Vapor ░░░░░░░░│░░░░░░░░░░░░     ← «Efectos 1» (44 px por fila; suma filas sola)
       ░░ Humo ░░░░░│░░░               ← «Efectos 2» (solo mientras dos efectos se encimarían)
                    ▲ cabezal
 [+ Agregar]  o, con un bloque elegido, [Quitar]   ← barra de acciones
 Video 2 · Cortar · Velocidad · Girar    [Listo]   ← panel del bloque elegido
```

1. **Vista previa en secuencia** arriba (`edit_sequence_preview`, ED-01b): el video entero en
   orden, gratis y en el navegador, con **un solo reloj** compartido con la línea
   (`[data-edit-sync]`). Debajo del cuadro no va la hora: la única es la de la regla.
   **Tamaño (m-25362402):** la vista previa tiene alto propio, que sale del alto de la pantalla y no del
   ancho del paso: `min(62svh, 40rem)` en escritorio y, en el teléfono, casi todo el ancho útil con un
   tope de 60svh; siempre 9:16, igual con la barra lateral abierta o cerrada. Con un bloque elegido
   baja a 40svh para dejarle sitio a su panel, **solo cuando está apilada**; en el paso ancho el panel va
   en el lateral y la vista previa conserva su tamaño. **Ya no va pegada** en ninguna disposición: con
   62svh de alto, pegada bajo el encabezado no dejaba sitio y la pista pasaba por detrás. La vista previa,
   la pista y la barra «Agregar» van en el flujo, en ese orden, y se desplaza la página; la pista nunca
   queda detrás de la vista previa. Nada de esa columna lleva `z-index`. La tarjeta «Video de
   inspiración» se ajusta a su contenido: en columna, el texto no tiene base de alto (`flex: 0 0 auto`).
2. **Regla de segundos**, con la hora en texto.
3. **Tres pistas**, siempre visibles y en este orden: «Fotos y videos», «Textos», «Efectos». Una
   pista vacía no desaparece: queda como una fila en blanco de la misma altura, sin texto de
   ayuda, y su nombre accesible dice que está vacía («Pista de textos vacía»,
   `EMPTY_TRACK_NAMES`).
4. **Filas de «Efectos»** (Deivid, 2026-11-20, #759): la pista suma una fila sola cuando dos
   efectos se encimarían y la quita cuando ya no hace falta. Con una sola fila se llama
   «Efectos»; con dos o más, «Efectos 1», «Efectos 2»… (`lane_name`). Un efecto pasa de una
   fila a otra arrastrándolo hacia arriba o hacia abajo. **No hay «+ Pista»**: el dueño nunca
   crea pistas a mano.
5. **Bloques:** cada foto, video, texto o efecto es un bloque con ícono **y** nombre (nunca solo
   color, P1). Cada bloque de foto o video lleva su propio cuadro (m-25026650, #761). La pista de
   video **nunca tiene huecos**: recortar, quitar o mover corre los bloques de después; textos y
   efectos se quedan en su hora.
6. **Cabezal:** una línea vertical de acento que marca el momento que muestra la vista previa.
   Es un `<input type="range">` nativo («Momento del video»).
7. **Tiradores:** solo en el bloque elegido, uno al inicio y otro al final, **por fuera** del
   bloque para que el dedo no tape lo que recorta. En un texto o un efecto lo recortan en el
   tiempo; en el video propio lo recortan o lo alargan **dentro de su archivo** (ED-03, #743).
8. **Barra de acciones**, en la cápsula flotante `.q-island`, debajo de las pistas. Sin nada
   elegido: un solo **«Agregar»**, el `orbit_menu` de §5.9: el «+» gira a «×» y abre, hacia la
   derecha (Deivid, 2026-11-16), «Foto o video · Texto · Efecto · Pedir una idea». Cada opción
   abre **un solo panel lateral con pestañas** («Agregar a tu video»: «¿Con qué lo armamos? ·
   Texto · Efecto · Pedir una idea», Deivid 2026-11-17); nunca agrega sola. Con un bloque
   elegido, la barra de «Arma tu video» muestra hoy solo **«Quitar»**: lo demás vive en el panel,
   un solo lugar por acción (`EDITOR_ACTIONS`).
9. **Panel del bloque elegido**, debajo de la barra; habla de **un solo bloque a la vez** y
   siempre termina en «Listo», que quita la selección:
   - **video propio:** «Cortar» (corta donde está el cabezal; Deivid 2026-11-17: sin
     «Desde/Hasta»), «Velocidad» y «Girar»;
   - **texto y efecto:** «Empieza / Termina» con «− ½ s / + ½ s», y el lugar del texto
     «Arriba · En el medio · Abajo»;
   - **foto:** dura 2 s; cambiar su duración (1–5 s, D-T1) llega con ED-14.

**Tamaños y reglas fijas.**

- **1 s = 44 px en el celular** (`PX_PER_SECOND`), así el bloque más corto (1 s) ya mide 44 px
  de toque.
- **Toques de 44 px como mínimo:** botones de la barra de 44 px de alto; tiradores por fuera del
  bloque (44 × 56 px en la pista de video, 44 × 44 px en las otras).
- **Imán de ½ s siempre** (`STEP_S`), al arrastrar y con «− ½ s / + ½ s». Mientras se arrastra, un
  globo dice la hora.
- **Sin zoom** (D-T5): ni botones ni pellizco.
- **«Velocidad»** es una acción del bloque de video, no un efecto (D-T3): Normal · ×2 · ×3 · ×5 ·
  ×10 · ×20, cada una disponible solo si el resultado dura 3–60 s (Deivid, 2026-11-17); la que no
  cabe queda no disponible con su motivo.
- **Límites dichos antes del choque:** 8 fotos o videos (`SEGMENTS_MAX`), 1 s por tramo como
  mínimo, 8 efectos (`EFFECTS_MAX`) y un video final de 3 a 60 s. Al llegar al límite, el botón
  queda no disponible (`q-button-off`, §5.5) con su motivo.
- **Textos:** el contrato admite hasta 3 (D-T2, `TEXT_LAYERS_MAX`); la pantalla de hoy maneja
  **uno** (`texto-1`) y los otros dos llegan con ED-13.
- **Efectos:** solo las capas que la biblioteca ofrece (`effects_data/v3.json`: humo, brasas y
  vapor), primero las del rubro del negocio; el mismo efecto puede repetirse sin pisarse a sí
  mismo (D-T2).

**En el celular** (cuando el componente mide menos de 52rem, medido en su propio contenedor
`q-tl`, nunca en la ventana):

- El cabezal queda **fijo al centro** y las pistas se deslizan debajo, **dentro de su caja**:
  la página nunca se desplaza de lado. Deslizar las pistas mueve el cabezal y la vista previa.
- Nombres de pista en `aria-label`, no visibles.
- **Mover:** se mantiene apretado el bloque un momento (300 ms, `LONG_PRESS_MS`), se levanta y se
  arrastra; los demás hacen lugar. Al levantarlo, la línea viva dice «Suelta donde quieras
  ponerlo.». No hay botones para mover (D-T6).
- La dirección guarda el bloque elegido (`?bloque=video-2`).

**En escritorio** (componente de 52rem o más):

- Las pistas ocupan todo el ancho y **se ajustan al largo del video** (uno de 12 s cabe entero);
  los nombres de pista se ven a la izquierda. La vista previa va centrada sobre la línea.
- Un clic en la regla mueve el cabezal.
- Tiradores, imán, arrastre con el ratón y panel funcionan igual que en el celular. Lo nuevo se
  agrega por «Agregar» y su panel lateral (no hay un panel aparte de medios para arrastrar a la
  pista).

**Accesibilidad** (§8):

- La línea es un grupo con `aria-label` «Línea de tiempo de tu video» y tres listas: «Fotos y
  videos», «Textos» y «Efectos». Cada bloque es un `<button>` alcanzable con Tab, con nombre
  completo y `aria-pressed` cuando está elegido.
- **Enter** elige el bloque y lleva el foco a su panel; **Escape** dentro del panel lo cierra y
  suelta el bloque.
- **←/→ sobre un bloque de video o foto lo cambian de lugar** («Usa las flechas para cambiarlo de
  lugar.»); sobre un texto o un efecto lo corren ½ s («Usa las flechas para cambiar cuándo
  sale.»). **↑/↓ sobre un efecto** lo pasan a otra fila. Cada ayuda vive una vez, en un `span`
  oculto, y el bloque la señala con `aria-describedby`.
- **El cabezal es un control deslizante** («Momento del video», `aria-valuetext` «0:05 de 0:12»).
  **Los tiradores también son `role="slider"`** con su `aria-valuetext`, con el mismo paso de ½ s.
- El panel repite con botones lo que hacen los tiradores de un texto o un efecto: «− ½ s /
  + ½ s». Mover no tiene botón (D-T6).
- **Se guarda al momento y no hay «Deshacer»** (D-E6; Deivid quitó «Deshacer» el 2026-11-19,
  #743). Cada cambio se anuncia **una vez** en la línea viva `role="status"` de la línea de
  tiempo («Moviste el video 2.», «Pusiste el video 2 ×10.»…). No hay botón «Guardar».
- `prefers-reduced-motion`: la lente del bloque elegido salta sin deslizarse, la pantalla lleva
  al panel sin desplazamiento suave y los bucles de efectos de la vista previa se detienen.

**Lo que NO hace** (ADR 50 §1.7). Tiene el estilo de un editor con línea de tiempo, pero **no es
un editor de video:** sin zoom, sin fotogramas clave, sin recorte cuadro a cuadro, sin capas
libres, sin pistas de audio aparte, sin huecos ni bloques encimados en la pista de video, y sin
pistas que el dueño cree a mano (no hay «+ Pista»). **Transiciones:** el Clip no tiene; entre
partes llegan con el editor de Video por partes (ED-07). Deivid decidió (D9) ofrecer solo
«corte» hasta EF-16; el cambio va en un PR aparte (ADR 50 §6.1 #2a). No genera nada:
todo lo que está en la pista se ve gratis en la vista previa antes de crear; lo que cuesta pasa
al tocar «Crear». En la pantalla nunca se escriben «timeline», «track», «clip», «capa», «frame»,
«render», «split» ni «trim»; «Cortar» es la palabra del dueño.

**Mover en la vista previa y logo del video** (m-25454613 y m-25454614; plan firmado en
`docs/plan-mover-textos-y-marca.md`). Se enciende con `edit_sequence_preview(move=…)`; apagado por
defecto, y «Editar video» muestra lo guardado sin dejar mover.

- **Lo que se ve es el video final.** `assets/preview-layout.js` pinta los textos y el logo con el
  cálculo del video final (`assets/video-text-layout.js`, generado con `just preview-layout`; no se
  edita a mano). Si ese cálculo rechaza un texto o el script no carga, el texto se ve con el CSS de antes.
- **Elegir y mover** (`assets/preview-drag.js`): con el mouse se arrastra directo; con el dedo, un toque
  elige y luego se arrastra, así la página se puede desplazar por encima. Solo se toma lo que se ve en ese
  momento; el texto elegido se ve entero mientras el video está en pausa. Área de 44 px como mínimo y
  borde blanco sobre lo dibujado. Mientras se arrastra se ven la zona segura y las guías del centro, con
  imán. Un toque fuera, dentro del cuadro, o Escape lo suelta.
- **Teclado:** Tab llega a cada texto y al logo; las flechas mueven 1 % y con Mayúsculas 5 %. La
  posición se dice en palabras (`POSITION_WORDS`, «Arriba a la izquierda»), nunca en números.
- **Un texto movido** no tiene marcado «Arriba», «En el medio» ni «Abajo»; tocar uno lo devuelve a ese
  sitio. «Franja» solo sube y baja, y se explica.
- **Logo:** pestaña propia del panel lateral (`logo_panel`), solo en un Clip armado por el dueño. Uno por
  video, durante todo el video; se elige la versión y el tamaño, y se quita. También está en «Agregar»
  (después de «Efecto») mientras quepa: con las partes con IA encendidas «Agregar» ya tiene sus 7
  opciones y queda solo la pestaña. Sin logo propio, el video no lleva ninguno.
- **El cuadro no cambia de tamaño** al elegir o soltar: con algún texto o logo mide lo mismo que con
  algo elegido (`40svh` en contenedor angosto). Debajo, una sola línea dice qué hacer («Toca un texto o
  tu logo…» / «Arrástralo…») y, en su lugar, por qué no se mueve hacia los lados.
- **Al cerrar el panel** («Listo»), el texto o el logo recién puesto queda elegido, con el foco en su
  agarre y el cuadro a la vista.
- **Pestañas en el teléfono:** «¿Con qué lo armamos?» y «Texto en pantalla» se dibujan como «Fotos y
  videos» y «Texto» (`FLOW_TAB_SHORT`); el nombre completo queda en `aria-label` y `title`. Con seis o siete pestañas la barra pasa a una segunda
  fila (`.q-flow-seg`); ningún rótulo se monta sobre otro.
- **Qué tapa a qué** se dice debajo de la vista previa y nunca impide crear.

**Reglas del editor** (m-25026602). Son las reglas E1–E6 que ux-designer propuso el 2026-11-13
en el ticket ED-00 (m-25026602), a pedido de Deivid. No son las decisiones D-E1…D-E6 del ADR 50
§2.2, aunque nacieron el mismo día. La línea de tiempo editable que Deivid firmó el 2026-11-14
(D-T1…D-T6, «Escritorio y celular adaptado») cambió algunas. Deivid firmó esta versión el
2026-11-26. Así quedan:

| Regla | Qué dice hoy | Firmada |
|---|---|---|
| E1 | El editor es **un paso, no el flujo**: vive dentro del marco de pasos de §4.5 («‹ destino · Paso N de M», pie «Atrás · Siguiente»). | Propuesta el 2026-11-13; sigue el 2026-11-14 |
| E2 | **Un bloque elegido a la vez:** el panel trabaja siempre sobre una sola cosa. Antes era «una herramienta abierta a la vez». Absorbe la antigua E4: las fichas «Todo · 1 · 2…» ya no hacen falta. | Forma nueva, 2026-11-14 |
| E3 | **Todo viene armado:** lo que eligió el dueño llega en su orden y «Siguiente» funciona sin tocar nada. Lo único obligatorio es tener algo que mostrar. | Propuesta el 2026-11-13; sigue el 2026-11-14 |
| ~~E4~~ | *Absorbida por E2:* «se elige qué editar antes de editarlo» («Todo el video» o «Parte 2»). | 2026-11-14 |
| E5 | **Lo que se ve es lo que sale.** Cuando no es así, la pantalla lo dice. | Propuesta el 2026-11-13; sigue el 2026-11-14 |
| ~~E6~~ | *Retirada:* «nada de precisión de mouse: sin arrastrar bordes en la línea, sin zoom». Ahora los bordes se arrastran con tiradores de 44 px (D-T1…D-T6). El zoom sigue fuera (ver «Lo que NO hace»). | Retirada el 2026-11-14 |

**Decisiones de Deivid (2026-11-14), textuales, y cómo quedaron.**

| Decisión | Respuesta de Deivid | Qué fija hoy |
|---|---|---|
| D-T1 · ¿Qué es una foto en la línea? | «Foto quieta de N s (Recomendado)» | Una foto es un bloque quieto de 1 a 5 s, gratis y visible en la vista previa. Hoy entra con 2 s; cambiar su duración llega con ED-14. «Darle movimiento con IA» queda fuera (ED-14). |
| D-T2 · ¿Varios textos y el mismo efecto dos veces? | «Sí, hasta 3 textos (Recomendado)». El mismo efecto se puede repetir, cada uno con su inicio y su fin. | El contrato v2 (ED-15) admite hasta 3 textos y efectos repetidos sin pisarse a sí mismos. La pantalla maneja hoy un texto; los otros dos llegan con ED-13. |
| D-T3 · ¿Dónde va «Cámara rápida»? | «Velocidad del bloque (Recomendado)» | «Velocidad» es una acción del bloque de video, no un efecto: Normal · ×2 · ×3 · ×5 · ×10 · ×20, cada una solo si el resultado dura 3–60 s (Deivid, 2026-11-17). |
| D-T4 · Miniaturas en la pista de video | «Un cuadro ya, tira después (Recomendado)» | Un cuadro por bloque ya (#761); la tira de cuadros del servidor después (ED-11, m-25026650). |
| D-T5 · ¿Zoom? | «Sin zoom (Recomendado)» | 1 s = 44 px en el celular; ajustada al ancho en escritorio. |
| D-T6 · ¿Cómo se ordena en el celular? | «Solo arrastrar» | En el celular solo se mantiene y arrastra, sin botones; en escritorio, además, ←/→ con el teclado, sin botones visibles. ux-designer recomendaba sumar «‹ Antes / Después ›». |

**Riesgo aceptado (D-T6):** en el celular, quien no puede arrastrar no puede reordenar (WCAG 2.5.7).

**Tokens y primitivas que usa** (ningún color nuevo):

| Parte | Con qué se dibuja |
|---|---|
| Bloque | borde y fondo por tipo: video con el lavado del acento (`--accent-a4`), foto y texto en gris, efecto con borde punteado del acento; `--q-radius-control`; cuadro con `media_thumb` (§5.9) |
| Bloque elegido | borde de 2 px `accent-9`; foco `--q-focus-ring` (§8); `aria-pressed` |
| Pista vacía | fila en blanco de la misma altura; mientras se arrastra un efecto hacia una fila nueva, su lugar se marca con borde punteado del acento |
| Regla y horas | la hora en texto; los valores del panel con `.q-nums` |
| Cabezal y tiradores | `accent-9` (sólido del acento, §3.1) |
| Globo con la hora | el globo de arrastre de `.q-tl` (la hora mientras se arrastra) |
| Barra de acciones | `rx.button` `surface` con ícono, en `.q-island`; «Agregar» = `orbit_menu`; no disponible = `q-button-off` |
| Panel del bloque | `.q-tl-panel`; «Velocidad» y lugar del texto con el menú segmentado del kit (`.q-source-seg`); «Listo» = `rx.button` |
| Panel lateral de «Agregar» | `drawer` (§5.8) con pestañas |
| Línea viva | `role="status"` bajo la línea de tiempo |
| Movimiento | la lente `.q-glass-blob` bajo el bloque elegido; sin transiciones con `prefers-reduced-motion` |
| Arrastre | `assets/timeline-drag-core.js` (la cuenta, probada con node) y `assets/timeline-drag.js` (el DOM) |

Demo en `/design`: sección "Línea de tiempo".

### 5.10.1 Parte con IA en la línea de tiempo (m-25026602, patrón firmado)

> **Estado:** **firmado.** Deivid firmó los mockups el 2026-11-26 y respondió las 9 preguntas
> el mismo día (abajo). Lo propuso ux-designer el 2026-11-26 a partir del plan
> `docs/plan-editor-unico-clip-partes.md` y del ADR 50 §13 (el editor único). Mockups:
> `docs/mockups/editor-unico/` (copia fiel de los firmados; se abren con doble clic) —
> `index.html`, `01-pista.html` (la pista y el muestrario de
> estados), `02-panel-bloque-ia.html` (el panel), `03-agregar.html` («Agregar» y los topes),
> `04-crear.html` («Revisa y crea» y «Probar esta parte»), `05-resultado.html` (progreso,
> aprobar y finales) y `06-hacer-uno-parecido.html`; notas y decisiones D1–D22 en `notas.md`.
> Código del patrón: los tokens `--q-ai-*` en `assets/qualify.css`, las clases en
> `assets/qualify-creative.css` («The AI part on the timeline»), `T.AI_SCALE` / `T.AI_ICON`
> en `Qualify/ui/tokens.py` y `ui.ai_mode_tag` en `Qualify/ui/primitives.py`. La pantalla
> que lo monta llega con ED-07 (m-25026638, PR 6 del ADR 50 §13.7), detrás de
> `QUALIFY_CLIP_AI_PARTS`.

**Para qué.** En el editor único (ADR 50 §13), una parte que hace la IA es **un bloque más de
«Fotos y videos»**, junto a las fotos y los videos del dueño. El dueño tiene que ver de un
vistazo **qué hace la IA, qué falta crear y qué ya se pagó**, sin un cartel encima de cada
parte. No es un componente nuevo: es una variante de `.q-tl__block` (§5.10).

**Rol de color «hecho con IA».** Ningún color nuevo en el sentido de §9.2: se usa la escala
**iris** de Radix, que el sistema ya carga para el lavado de la zona «Publica» del sidebar
(§3.1, `iris-a3`). Lo nuevo es el **rol** (Deivid, respuesta 4), como una zona y no como un
estado: el estado de la parte conserva su tono de siempre.

| Token | Paso iris | Para qué |
|---|---|---|
| `--q-ai-fill` | `iris-a4` | fondo del bloque y velo sobre su póster |
| `--q-ai-edge` | `iris-a7` | borde del bloque creado |
| `--q-ai-edge-plan` | `iris-a8` | borde punteado del bloque sin crear |
| `--q-ai-ring` | `iris-a9` | anillo de la insignia del modo y de la marca de la vista previa |
| `--q-ai-ink` | `iris-12` | color de texto del bloque mismo (≥ 4.5:1 sobre `iris-a4`): lo heredan los íconos que no van en una cápsula, como el «Aa» o el ícono de respaldo cuando no hay póster |
| `--q-ai-icon` | `iris-11` | el ícono «i» del motivo del modo, en el panel. Lo usa ED-07: hoy ninguna clase lo lee |

En Python: `T.AI_SCALE = "iris"` (para `color_scheme` de una insignia) y `T.AI_ICON =
"sparkles"` (el ✦). **Nunca solo el color** (P1): el bloque IA siempre lleva el ✦, la palabra de
su modo y, después de crear, la palabra de su estado. No hay un color por modo: el ícono y la
palabra bastan.

**Anatomía** (56 px de alto, la altura de la pista de medios; `01-pista.html`):

```
┌──────────────────────────────┐   borde: punteado 2 px (sin crear) · lleno 1 px (creada)
│ (✦ ↳ Sigue a la anterior)    │   línea 1: ✦ + insignia corta del modo (.q-tl__mode, una categoría)
│ [Parte con IA 2 · 3 s]       │   línea 2: nombre y segundos (sin crear) · o su estado (creada)
└──────────────────────────────┘   fondo: póster (corte del reel o foto del producto) atenuado · o su propio cuadro
```

- **Nombre:** «Parte con IA n», con su propia cuenta, como «Foto n» y «Video n» (D1). La
  palabra «bloque» no aparece en ningún texto de pantalla.
- **Póster** (`.q-tl__pic`, sin cambio): antes de crear, el corte del reel o la foto del
  producto, atenuado (`opacity .45`, `saturate(.4)`); después, el cuadro de su propio video (la
  tira de cuadros de ED-11b cuando exista). Encima va un velo iris para que se lean las letras.
- **Insignia corta del modo** (`.q-tl__mode`, respuesta 8): ✦ + ícono del modo + palabra
  (`.q-tl__mode-word`). Es una **categoría** (como `tag`, §5.3), no un estado.

  | Modo | Ícono (lucide) | En la pista | Nombre completo, en el panel |
  |---|---|---|---|
  | `reference` | `wand-sparkles` | «Nueva» | «Nueva, inspirada en el original» · «Nueva, con tu producto» · «Nueva, con tu marca» |
  | `edit` | `copy` | «Igual al original» | «Igual al original, con tu producto» |
  | `extend` | `corner-down-right` | «Sigue a la anterior» | «Sigue a la anterior» |

  La insignia de `extend` usa `FORM_EXTEND` («Sigue a la anterior») y **no** `FORM_EXTEND_OF`
  («↳ Sigue a la anterior»): la flecha ya la dibuja el ícono `corner-down-right` y no se repite.
- **Estado** (`.q-tl__state`, después de crear): una marca en su tono + la palabra
  (`.q-tl__state-word`), como `signal_pill` (§5.2). La marca es el punto, salvo donde la columna
  «Marca» de la tabla dice otra cosa: los errores y avisos llevan un ícono con forma para que una
  parte de 1–2 s, que esconde la palabra, no lo diga solo con el color. Las palabras y los tonos
  son los de `part_progress_vm.STATE_WORDS` y `STATE_TONES`, sin reescribirlos.
- **Letras sobre la imagen:** las tres cápsulas (modo, nombre, estado) son negras
  (`black-a10`) con letra blanca (`white-a12`), como el nombre de un bloque con cuadro (ED-11),
  para que se lean en el tema oscuro y en el claro. El iris queda en el fondo, el borde y el
  anillo de la insignia (`--q-ai-ring`). El velo sobre el póster va de `black-a6` a
  transparente encima del iris, para que el iris se siga viendo también en el tema claro.
  *Ajuste al pasar los mockups al repo:* los mockups (solo tema oscuro) usaban letra `iris-12`
  y la palabra del estado en su tono-11; en el tema claro esas letras quedaban oscuras sobre
  negro.
- **Marcado:** `<button class="q-tl__block" data-tl-block="ai" data-ai-state="…">`, con
  `aria-pressed` cuando está elegido y su nombre completo en `aria-label`.

**Estados** (`data-ai-state`: los de `PartState` más `plan`):

| `data-ai-state` | Palabra | Marca | Tono | Borde | Fondo | Tiradores |
|---|---|---|---|---|---|---|
| `plan` (sin crear) | (nombre y segundos: «Parte con IA n · 5 s») | — | — | punteado 2 px `--q-ai-edge-plan` | póster atenuado | segundos, de 1 en 1 s (1–10) |
| `queued` | «En fila» | reloj (`clock`) | `neutral` | 1 px `--q-ai-edge` | póster atenuado | no (se está haciendo) |
| `creating` | «Creando» | cargador del sistema, chico | `info` | 1 px `--q-ai-edge` | póster atenuado | no |
| `review` | «Para revisar» | punto | `warn` | 1 px `--q-ai-edge` | su cuadro | recorte dentro del video hecho, ½ s, gratis |
| `ready` | «Lista» | ✓ (`check`) | `ok` | 1 px `--q-ai-edge` | su cuadro | recorte dentro del video hecho, ½ s, gratis |
| `failed` | «No salió» | cruz (`circle-x`) | `error` | 2 px `tomato-9` | póster | no |
| `refused` | «No se pudo con el original» | aviso (`triangle-alert`) | `warn` | 2 px `amber-9` | póster | no |
| `redo` | «Hay que rehacerla» | aviso (`triangle-alert`) | `warn` | 2 px `amber-9` | su cuadro | no |
| `expired` | «Venció» | aviso (`triangle-alert`) | `warn` | 2 px `amber-9` | póster | no |

La parte **elegida** lleva, como cualquier bloque, borde de 2 px `accent-9`; si está sin crear,
el borde sigue punteado (elegida y todavía libre de cambiar). **También si está en error o en
aviso:** el borde pasa a `accent-9` y se pierde el rojo o el ámbar mientras esté elegida, pero
la palabra y la marca del estado siguen ahí y el panel dice el motivo. Al **levantarla** para
arrastrarla (`.q-tl__item--lifted`) toma el mismo borde de acento y conserva el punteado. Lo que necesita una decisión («No
salió», «No se pudo con el original», «Hay que rehacerla», «Venció») baja a una tarjeta a lo
ancho debajo de la pista, con el motivo y los botones («Intentar de nuevo», «Hacerla nueva»,
«Quitar parte»): en una parte de 4 s no caben un motivo ni dos botones de 44 px (D15).

**Anchos angostos.** `@container q-tl-block` mide la **caja de contenido** del bloque, no el
bloque: el ancho menos el relleno y el borde. Por eso el bloque IA lleva un relleno de 4 px (los
otros bloques, 8 px). 1 s = 44 px en el celular:

- **5 s (220 px):** todo: ✦, ícono, palabra del modo, nombre y segundos o estado.
- **Contenido de hasta 7.5rem (120 px):** se ocultan la palabra del modo y los segundos. Quedan
  los íconos y sigue visible el nombre o el estado, con «…» si no cabe. Esto alcanza a las
  partes de 2 s (88 px, ~78 px de contenido) y también a una de 3 s sin crear (132 px; con su
  borde punteado de 2 px le quedan 120 px). Una de 3 s ya creada muestra la palabra del modo,
  cortada con «…», **solo mientras su borde es de 1 px** (`queued`, `creating`, `review`,
  `ready`). En `failed`, `refused`, `redo` y `expired`, y al elegirla o levantarla, el borde es
  de 2 px y la palabra se oculta.
- **Contenido de hasta 3.25rem (~52 px; un bloque de unos 64 px o menos, como una parte de
  1 s):** se ocultan también la palabra del estado y el nombre, y la cápsula pierde su relleno
  para que quepan el ✦ y el ícono del modo. Queda la marca del estado: el punto o, en un error o
  un aviso, su ícono con forma. *Cambio sobre la nota firmada (D4, «con 70 px o menos se oculta
  la palabra del estado»):* a 1 s también se esconde el nombre, porque «Parte con IA 1» no cabe
  ni cortado.
- **Contenido de hasta 1.5rem:** solo el ✦.
- **Con cuadro (`data-tl-pic="1"`):** la pista pone ese atributo en todo bloque con imagen, y la
  regla de ED-11 que esconde el nombre bajo 4.5rem **no** aplica dentro de la cápsula de la parte
  con IA: su nombre solo se esconde en el corte de 3.25rem, nunca deja una cápsula vacía.
- **Con transición de entrada (`data-tl-in="1"`):** como cualquier bloque, su contenido empieza
  después de la franja de la unión, con los 4 px del bloque IA.
- El nombre completo siempre está en `aria-label` y en el panel: «Parte con IA 1, Nueva, de
  0:06 a 0:11, sin crear».

**Reglas.**

1. **Una parte con IA va siempre a ×1:** en su panel no hay «Velocidad», «Girar» ni «Cortar»
   (ADR 50 §13.2). La velocidad solo aplica a los bloques propios.
2. Las uniones, los textos y los efectos funcionan igual a su lado y encima (ADR 50 §13.10,
   respuesta 2).
3. Nunca se dibuja solo el color: siempre ✦ + insignia + palabra.
4. En el celular la insignia se acorta a íconos; el nombre completo siempre está en
   `aria-label` y en el panel.
5. La insignia del modo es una categoría; el estado es una señal (§5.3, «¿qué badge?»).
6. **Excepción al imán de ½ s** (respuesta 5): antes de crear, los segundos de una parte con IA
   son **enteros, de 1 a 10** («− 1 s / + 1 s» y tiradores con imán de 1 s), porque
   `VideoPartPlan.seconds` es entero. Después de crear, los tiradores recortan dentro del video
   hecho con el imán de ½ s de siempre, gratis.
7. No hay botones sobre la parte en la pista: las acciones van en el panel o en la tarjeta de
   decisiones.
8. **«Sigue a la anterior» solo continúa una parte con IA que esté justo antes** (versión 1),
   nunca un video propio ni una foto. Si el bloque de antes no es una parte con IA, la opción
   queda no disponible en «¿Cómo la hacemos?», con su razón (D8).

**Insignia completa en el panel** (respuesta 8, `02-panel-bloque-ia.html`): en el panel de la
parte, el modo se muestra con su nombre completo en `ui.ai_mode_tag(label, icon)` (`rx.badge`
`surface` en `T.AI_SCALE`, con ✦ + ícono del modo). Debajo de «¿Cómo la hacemos?» va el motivo
(`MODE_REASON_TEXTS`) con el ícono «i» en `--q-ai-icon`; si el dueño cambió el modo, la misma
línea dice «Lo cambiaste tú.» (ícono lápiz) con «Volver a lo que te propusimos» al lado (D7).
Las opciones de «¿Cómo la hacemos?» son `choice_card` con `role="radio"`; la que no se puede
elegir queda enfocable (`aria-disabled`) con su razón en ámbar, como `q-button-off` (D8).

**Marca en la vista previa** (`.q-ai-mark`): mientras el cabezal está sobre una parte con IA sin
crear, la vista previa muestra su póster con «✦ Parte con IA 1 · se crea al tocar «Crear»».
Es una cápsula en la esquina superior izquierda del cuadro (8 px de arriba y de la izquierda,
como `.preview__ai` del mockup), de 1 o 2 renglones como mucho: si no cabe, el texto termina en
«…» y el texto completo queda en su nombre accesible (`aria-label`). Nunca tapa el botón de
reproducir ni los controles (m-25026638, prueba en vivo). Con un renglón se ve como píldora: su
radio de `0.75rem` pasa la mitad de su alto (~20 px); con dos renglones quedan esquinas de
`0.75rem`. En un cuadro de menos de 9rem de ancho (el celular, ~81 px) muestra solo el nombre,
«✦ Parte con IA 1», nunca una forma corta nueva. Con un campo del editor enfocado se esconde,
como la nota.

**«Revisa y crea» con dos gastos** (D12, `04-crear.html`). El paso 3 separa **cuándo** se gasta
cada cosa, porque la confusión más probable es entre vistas previas y segundos (las cifras son
las del ejemplo del mockup: 2 partes con IA, una de 3 s):

- **«Ahora, al crear»:** «2 vistas previas, una por cada parte con IA. Te quedan 12. Tus fotos
  y tu video no gastan nada.»
- **«Después, al aprobar»:** «9 s de video, solo los de las partes con IA (la de 3 s cuenta como
  4). Este mes te quedan 40 s.»
- Debajo: «Si una parte no sale, no se descuenta su vista previa.»
- La línea corta se repite junto a «Crear» (§4.5): «Usa 2 vistas previas. Te quedan 12.»
- **Sin vistas previas** (D13): «Crear» queda apagado con su motivo, y se dice la salida gratis:
  «Si lo quieres hoy, quita las 2 partes con IA: con tus fotos y tu video se crea gratis.»
- **«Probar esta parte»** (respuesta 7) va en el panel de la parte, sin diálogo, con su línea
  de costo pegada: «Usa 1 vista previa. Te quedan {n}. Las demás las creas con «Crear».».
- **Aprobar** es un diálogo (`confirm_dialog`, §5.5): «¿Aprobamos tu video?», con «Aprobar y
  usar {n} s» / «Todavía no»; solo cuentan los segundos de las partes con IA (D18).

**Textos firmados nuevos** (todo lo demás sale de `part_editor_vm`, `reel_parts_vm`,
`mode_choice.MODE_REASON_TEXTS`, `parts.NOTICE_TEXTS`, `part_progress_vm`, `part_review_vm`,
`parts_start_vm`, `clip_editor_vm` y `clip_joins_vm`; en las palabras que se reusan, «la parte
n» pasa a «la parte con IA n», D16):

- «Parte con IA n»
- «Nueva» · «Igual al original» · «Sigue a la anterior» (insignia corta)
- «Sin crear · gratis hasta «Crear»»
- «Cuánto dura en tu video»
- «Se crea de 4 s y usa 4 s de tu mes. Cuando esté lista, eliges qué {n} s usar arrastrando sus
  barras.»
- «Lo cambiaste tú.» / «Volver a lo que te propusimos»
- «Probar esta parte»
- «Esto guía el texto y el tono de todo el video. Lo que escribas abajo dice qué se ve en esta
  parte.» (la caja «Todo el video»)
- «Tu video ya tiene 6 partes con IA, el máximo. Quita una para agregar otra.» (con escenas: «Las
  escenas con personaje también cuentan.»)
- «Tu video ya dura 60 s, el máximo. Acorta o quita una parte para agregar otra.» · «Solo
  quedaban 3 s: la parte nueva dura 3 s.» · «Tu video pasaría de 60 s.»
- «La siguiente es una foto tuya: solo se juntan dos partes con IA seguidas.»
- «Ahora, al crear» / «Después, al aprobar»
- «✦ Parte con IA 1 · se crea al tocar «Crear»»
- «¿Aprobamos tu video?» / «Aprobar y usar {n} s» / «Todavía no»
- «Pidiendo tus partes en alta calidad: van {k} de {n}» / «Preparando tu video final»
- «Mientras se prepara, tu video no se puede cambiar.»
- «Te armamos tu video como el reel…» (`06-hacer-uno-parecido.html`)

**Las 9 decisiones de Deivid (2026-11-26), y cómo quedaron.**

| # | Pregunta | Respuesta de Deivid | Qué fija |
|---|---|---|---|
| 1 | «Agregar → Parte con IA»: ¿la pone ya o abre el panel lateral? | La pone ya en la pista y abre su panel. | Entra en el cabezal con 5 s (o lo que quepa hasta 60 s), la foto del producto y el modo de la regla; el foco va a «¿Qué pasa en esta parte?» (D10). Excepción firmada a «nunca agrega sola» (§5.10, punto 8). |
| 2 | «Pedir una idea» con la pista ya armada | Agrega al final sin borrar nada. | Las partes propuestas van al final hasta los topes; la línea viva dice cuántas cupieron. |
| 3 | ¿Dónde vive el resultado? | En «Por aprobar», con el mismo editor. | La página del video (`/drafts/<id>`), cabeza «‹ Por aprobar», h1 «Tu video», sin «Paso N de M» (D14). |
| 4 | Color del bloque IA | La escala iris del sistema, con el rol nuevo «hecho con IA». | Tokens `--q-ai-*` y `T.AI_SCALE` (arriba). |
| 5 | Segundos antes de crear | Enteros, de 1 a 10. | Regla 6: única excepción al imán de ½ s. |
| 6 | ¿Se puede cambiar el video mientras se hacen los finales? | No: el video queda quieto. | «Mientras se prepara, tu video no se puede cambiar.», con `progress_panel` (§5.4) y la lista de partes (D19). |
| 7 | ¿«Probar esta parte» o «Probar este bloque»? | «Probar esta parte». | El botón del panel, con su línea de costo y sin diálogo (D11). |
| 8 | Insignia del modo | Corta en la pista, completa en el panel. | `.q-tl__mode` en la pista y `ui.ai_mode_tag` en el panel. |
| 9 | «Video o audio tuyo» de la hoja de la parte | En «Más opciones» del panel. | **Confirmado con el servidor (2026-11-26):** va en «Más opciones» del panel y **solo aparece en «Nueva»** (`reference`). El contrato lo acepta solo en ese modo, con un video mp4/mov o un audio mp3/wav del negocio. En «Igual al original» y «Sigue a la anterior» no se dibuja. **Reemplazado el 2026-11-27 (m-25142725):** el panel ya no trae «Fotos de tu producto» ni «Video o audio tuyo»; van en las pistas de referencias (abajo). |

**Lo que queda para ED-07.** El arrastre (`assets/timeline-drag.js`) todavía no trata un bloque
`ai` como una foto o un video: hoy solo cambia de lugar los bloques `video` y `photo`, y un `ai`
caería en el modo de un texto o un efecto (correrlo en el tiempo). ED-07 lo
suma al montar el bloque en la pista, junto con el ícono «i» del motivo (`--q-ai-icon`).

**Lo que NO hace.** No muestra el modo con colores distintos por modo. No pone botones sobre la
parte en la pista. No crea nada al agregarla: todo es gratis hasta «Crear» o «Probar esta
parte». No le da «Velocidad», «Girar» ni «Cortar» a una parte con IA.

**Accesibilidad.** Lo de §5.10 más: el nombre accesible del bloque dice todo («Parte con IA 1,
Nueva, de 0:06 a 0:11, sin crear»); las cápsulas son `aria-hidden` porque ese nombre ya las
lee; en alto contraste (`forced-colors`) se ocultan el póster y su velo y el punto del estado
toma el color del texto.

Demo en `/design`: sección «Parte con IA en la línea de tiempo» (`#parte-con-ia`), estática:
todos los estados, los anchos de 3, 2 y 1 s, un video y una foto propios para comparar, la
insignia completa del panel y la marca de la vista previa.

#### Pistas de referencias (m-25142725, firmado por Deivid el 2026-11-27)

> Mockups: `docs/mockups/referencias/` (copia fiel de los firmados; se abren con doble clic) —
> `docs/mockups/referencias/index.html`, las pantallas 01 a 07
> (`docs/mockups/referencias/01-pistas.html` … `docs/mockups/referencias/07-usar-tambien.html`)
> y `docs/mockups/referencias/notas.md`. Contrato:
> `docs/contrato-editor-unico.md` §3.4. Código: `Qualify/clip_refs_vm.py` (puro),
> `ui.timeline` (`refs=`, `_ref_group`), las clases «m-25142725: the reference tracks» de
> `assets/qualify-creative.css` y `timeline-drag-core.js` (`rowKind`). Detrás de
> `QUALIFY_CLIP_AI_PARTS`, leído como var del estado (`clip_ai_on`): apagado, nada cambia.

**Para qué.** Lo que la IA **mira** para hacer cada parte con IA (fotos, videos y audios) ya no
vive en el panel de la parte («Fotos de tu producto» y «Video o audio tuyo» se fueron): va en
pistas propias, debajo de las partes. Cada referencia aplica a las partes con IA que tiene
**encima** (si se solapan más de 0,05 s, contrato). No es un componente nuevo: son filas de
`.q-tl__lane` con bloques `.q-tl__block` que se mueven y se acortan como un texto o un efecto.

**Orden** (decisión 1): «Fotos y videos» → cabecera «✦ Para la IA · no sale en tu video»
(44 px, borde `--q-ai-edge`; la línea fina de 20 px queda solo cuando todavía no hay ninguna
referencia) → «Fotos de referencia» → «Videos de referencia» → «Audios de
referencia» → «Textos» → «Efectos». Esto amplía las «tres pistas» de §5.10: las de referencias
existen solo mientras el video tiene partes con IA; sin ninguna, el grupo no se dibuja (las
referencias se guardan).

**Anatomía.**

- **Columna por parte con IA** (`.q-tl__ref-col`, decorativa): fondo `--q-ai-fill` sobre el
  panel y borde `--q-ai-edge`, a lo ancho de las pistas de referencias. Fuera de las columnas,
  las pistas van **rayadas** (`.q-tl__lane--ref`): ahí no se usa nada.
- **Bloque de referencia** (`data-tl-block="refphoto" | "refvideo" | "refaudio"`): borde
  `--q-ai-edge`, su miniatura (foto o cuadro del video) o el ícono de su tipo (`image`, `film`,
  `audio-lines`), su nombre («Foto de referencia n», con su propia cuenta) y, si aplica, una
  etiqueta (`.q-tl__ref-tag`): «De tu producto», «No se usa» o «No se usa aquí». Sin ninguna
  parte que lo use, borde punteado (`data-ref-off="1"`). Nunca solo el color.
- **Filas:** varias referencias del mismo tipo que se enciman se apilan solas en filas
  («Fotos de referencia 1, 2…»); no hay «+ Pista». Arrastrada hacia arriba o abajo, una
  referencia cambia de fila **dentro de su tipo** (nunca abre una fila nueva: si cae encima de
  otra, la pantalla la baja a la primera fila libre).
- **Pistas vacías:** los tipos sin nada se pliegan en **una** fila de 44 px, sin rayado y con
  borde punteado, «Sin videos ni audios de referencia · Agregar» («Sin referencias todavía ·
  Agregar» si faltan los tres), en el celular y en escritorio. El texto y «Agregar» van en un
  solo `span` fijo a la izquierda; «Agregar» abre la pestaña en el primer tipo que nombra.
- **Producto** (decisión 2): al elegir el producto, sus fotos entran como **un solo bloque a
  todo lo largo**, «Combo Vecino · 2 fotos» con la etiqueta «De tu producto». Cada foto cuenta
  para el tope y se quita una por una en su panel («Fotos de tu producto»).

**Tope** (decisión 4): el máximo sale del modelo activo (`ai_parts.reference_caps()`; hoy,
Seedance, 9 fotos, 3 videos y 3 audios por parte): la pantalla nunca lo escribe fijo. Al
pasarse: cápsula ámbar en la esquina de arriba de la columna («⚠ 10 fotos · máx. 9»,
`.q-tl__ref-cap`, nunca sobre la línea «✦ Para la IA…»), la columna
en ámbar (`data-tone="warn"`), el bloque con borde ámbar, la tarjeta bajo la línea («La parte
con IA 1 tiene 10 fotos de referencia y la IA usa hasta 9. Quita una o muévela a otra parte.»),
el texto del contrato en el panel de la parte y «Siguiente» apagado con ese motivo.

**Panel de la referencia:** «Se usa en la parte con IA 1.» / «Se usa en las partes con IA 1 y
2.» (decisión 7) o el aviso del contrato, qué es («La IA la mira…; no sale en tu video»),
«Empieza · Termina», cómo cambiarlo (arrastrando su bloque, con imán a los bordes de cada
parte con IA) y «Usar también en el video» (no en un audio). «Quitar» va en la barra.

**Panel de la parte con IA:** «Lo que la IA mira aquí», de solo lectura, con miniaturas y
«Agregar una referencia»; un video o audio que la parte no usa en su modo va tachado con el
aviso `reference_mode_ignored`.

**Copias** (decisiones 5 y 6, gratis, independientes): «Usar también como referencia» (en el
panel de una foto o un video propio) la copia **justo debajo**; «Usar también en el video» la
pone en «Fotos y videos» en la unión más cercana y corre lo que viene después (cuenta para los 8
bloques y los 60 s).

**«Agregar».** La opción del «+» («Mostrar a la IA», elegida por Deivid el 2026-11-27: la
píldora toma 16 caracteres) se ve apagada sin partes con IA, con el motivo encima del «+»:
«Primero agrega una parte con IA: las referencias son para ella.». La pestaña tiene «Foto ·
Video · Audio» y, una debajo de la otra, «De tus productos» (miniaturas) y «De tu teléfono».

**Accesibilidad.** El grupo se llama «Referencias para la IA (no salen en tu video)»; cada fila,
por su nombre; cada bloque lleva su nombre completo («Foto de referencia 1, de 0:02 a 0:07. Se
usa en la parte con IA 1.»; el del producto, «Combo Vecino, 2 fotos de tu producto, de 0:00 a
0:30. …»; uno que se pasa del tope suma «Esta parte tiene más fotos de las que usa la IA.») y
su ayuda (←/→ la mueve medio segundo, ↑/↓ cambia de fila), leída una vez desde un `span` oculto.
Las columnas y la línea fina son `aria-hidden`.

**Plegar el grupo** (m-25142725, firmado por Deivid el 2026-11-30 y cambiado por él ese mismo día
tras probarlo en vivo; mockups y notas en `docs/mockups/plegar-referencias/`). Solo existe con
al menos una referencia; sin ninguna queda la línea fina y «Sin referencias todavía · Agregar».

- **Desplegado (cabecera):** la línea fina pasa a ser **un `<button type="button">` de 44 px**
  (`.q-tl__ref-toggle`, id fijo `q-tl-refs-toggle`, `aria-expanded="true"`,
  `aria-controls="q-tl-refs"`), toda la fila el objetivo táctil: «✦ Para la IA · no sale en tu
  video» y, a la derecha, «Ver menos» con su flecha, dibujado como botón suave (32 px) pero
  parte del mismo botón. Debajo, las filas dentro de `#q-tl-refs` (`role="group"`, nombre
  «Referencias para la IA (no salen en tu video)»). Siempre empieza desplegado, también en el
  celular.
- **Plegado: una fila corta por parte, del largo de la parte** (decisión de Deivid tras la
  prueba en vivo, 2026-11-30; reemplaza la fila única firmada). Una pista de 44 px
  (`.q-tl__ref-fold-lane`) con, debajo de cada parte con IA que tiene algo, una fila
  (`.q-tl__ref-fold-row`) que empieza y termina donde la parte, con las mismas variables que los
  bloques (`--b-start`/`--b-len`: px en el celular, % en escritorio). Cada fila es un `<button>`
  que despliega todo (`aria-expanded="false"`, `aria-controls="q-tl-refs"`, id fijo por parte,
  `q-tl-refs-part-{n}`) con la anatomía de la fila del producto (§5.6): burbujas
  `.q-avatar-stack`, «Para la IA» chico arriba del total de **esa** parte («3 fotos y 1 video»;
  las fotos del producto cuentan una por una en cada parte a la que aplican) y «Ver más» (solo la
  flecha; la palabra sigue para el lector). Hasta 4 burbujas, o 3 y «+N»; lo que la parte no usa
  va primero, con borde punteado `--amber-9`. `#q-tl-refs` lleva `hidden`: ni el Tab ni el lector
  entran a lo que no se ve; las columnas `.q-tl__ref-col` siguen detrás, tenues.
- **Fila angosta:** cada fila es un contenedor (`container: q-tl-fold`). Por debajo de **10 rem**
  (`clip_refs_vm.NARROW_REM`: una parte de 2 s mide 88 px en el celular) muestra **una burbuja y
  «+N»** del resto (`.q-avatar-more--narrow`), sin palabras; desde 24 rem, «Ver más» con su
  palabra y el aviso entero tras «·». El total completo va siempre en el nombre del botón.
  Ninguna fila se pasa sobre la siguiente: su ancho es `min(max(largo de la parte, 44 px),
  hueco)`, con el hueco (`--b-room`, en segundos) hasta la próxima fila o el final del video.
  Si el hueco queda por debajo de 44 px (una parte corta en un video largo), la fila se queda
  en ese ancho con una sola burbuja y sin «+N»; su área táctil puede quedar por debajo de 44 px.
- **Lo que no está debajo de ninguna parte** (decisión de reflex-ui-engineer, no especificada):
  plegado, va en una fila corta propia sobre sus segundos (`q-tl-refs-off-{k}`, las que se
  enciman juntas), con borde punteado `--amber-9`, para que no se pierda.
- **Avisos sin desplegar:** en la fila de su parte, borde ámbar y, en lugar del total, la palabra
  corta («⚠ Sobra 1 foto», «⚠ 1 video no se usa», «⚠ 2 avisos»); entera si la fila es ancha
  («Sobra 1 foto en la parte con IA 1»). Ningún aviso despliega solo.
- **Nombre de cada botón** (armado en el servidor, igual en celular y escritorio): «Para la IA,
  no sale en tu video. Ver menos» / «Para la IA en la parte con IA 2: 3 fotos y 1 video. Ver
  más» / «Para la IA en la parte con IA 1: 10 fotos. Aviso: sobra 1 foto en la parte con IA 1.
  Ver más» / «Para la IA, debajo de ninguna parte con IA: 1 foto. Aviso: … Ver más». Las
  burbujas son `aria-hidden`.
- **Foco:** al plegar, a la fila corta de la parte que tiene el cabezal (o la primera); al
  desplegar, a la cabecera; los dos se piden por su id fijo. Quitar la última referencia lleva
  el foco a «Agregar» de «Sin referencias todavía».
- **Qué lo despliega sin el botón:** solo agregar una referencia, por cualquier camino (queda
  elegida, con su panel), y «Ver las fotos de esta parte» en la tarjeta del tope. Al plegar se
  cierra el panel de la referencia elegida y la línea viva dice «Lo que ve la IA quedó en una
  fila. La IA lo sigue usando igual.».
- **Memoria:** mientras se edita ese video (estado de la sesión, por una clave del video, nunca
  por su posición). Un video nuevo, o uno retomado con «Seguir después», empieza desplegado. No
  se guarda en el borrador, en el navegador ni en la cuenta.
- **Despliegue por parte (Deivid, 2026-11-30):** tocar la fila corta de una parte despliega
  solo esa parte (por la clave estable de la parte, nunca su número; `sin-parte` para lo que no
  está debajo de ninguna). Mientras alguna siga plegada queda la pista: plegada, la fila con
  burbujas (`aria-expanded="false"`); desplegada, una fila «Ver menos» del mismo largo
  (`aria-expanded="true"`, «Ver menos de la parte con IA {n}»). `#q-tl-refs` muestra solo las
  referencias de las partes desplegadas. La cabecera queda siempre arriba: «Ver menos» con todas
  desplegadas (pliega todo), «Ver más» con alguna plegada (despliega todo); plegado del todo, el
  grupo mide 88 px. Al desplegar una parte el foco va a su primera referencia (o a su «Ver
  menos»); al plegarla, a su fila corta, cerrando el panel si la elegida era suya.
- **Arrastrar plegado** (`timeline-drag.js`): la fila corta de la parte levantada viaja con ella
  (`data-tl-follow`, como las referencias desplegadas), y su globo dice «0:07 · sus referencias
  van con ella». Nunca se despliega sola. Si al soltar algo se quedó: «Una referencia no se movió
  porque estaba debajo de varias partes con IA. Toca «Para la IA» para revisarla.».
- Sin animación de alto (nada que respetar con «reducir movimiento»); ningún token nuevo.

---

## 6. Patrones de pantalla

### 6.1 Ciclo de vida de una lista (el patrón de todas las páginas de datos)

```
load_error != ""      → callout(load_error, "error")          (reemplaza la lista)
is_loading            → skeleton_card()/skeleton_rows()        (forma del contenido — nunca un spinner)
show_empty_state      → empty_state(...)                        (con la acción que lo resuelve)
else                  → la lista/tabla
action_error != ""    → callout(action_error, "warn")           (ENCIMA de la lista, no la reemplaza)
is_working            → loading_spinner("sm") + la frase        (sync/scraping/publicación en curso)
```

La distinción `load_error` (tomato, reemplaza) vs `action_error` (amber, encima) es de producto: si la lista en pantalla sigue siendo verdad, no se la quita. Y la de `is_loading` (skeleton) vs `is_working` (spinner) es la regla de espera de §5.4.

### 6.2 Acción destructiva
Botón `soft` gris con icono (§12.9-1) → `confirm_dialog` (§5.5) con título en infinitivo ("Desconectar cuenta"), descripción con la entidad y la consecuencia, «Cancelar» (soft gris) + verbo (solid tomato). La respuesta segura usa otra palabra solo si «Cancelar» se confunde: «Seguir editando», «Seguir aquí», «Seguir viendo resultados», «Todavía no». El verbo del botón, del título del diálogo y del toast posterior es **el mismo** (§7.3).

Orden fijo de las acciones, igual en el celular y en el computador: la principal, después las
secundarias en gris y «Descartar» al final, también en gris. Así están las tarjetas de Por aprobar y
Aprobados y la decisión de «Revisar publicación» (CONS-16).

### 6.3 Estado degradado accionable
Un estado que el usuario puede arreglar lleva **el botón que lo arregla dentro del mismo callout** (`degraded_banner`: "Volver a conectar"). Un icono de alerta sin acción es decoración.

### 6.4 Provisionalidad honesta
Lo que depende de una fuente no verificada se marca (`tone_badge("por verificar", "warn", icon="circle-help")` + tooltip con el motivo). Lo temporal se enmarca en `demo_notice`. Nunca se hace pasar por definitivo.

### 6.5 Página con configuración previa
Si el tenant no configuró (Clarity sin proyecto), la configuración sube arriba del cuerpo; una vez configurada, se pliega en un `rx.accordion` al final. La página siempre muestra el último snapshot guardado y dice cuánto cuesta refrescar.

---

## 7. Escritura UX

### 7.1 Voz
- **Español latino neutro, de tú.** "Conecta tu primera cuenta", no "Conecte su cuenta" ni "Conectá tu cuenta". Sin excepciones: el voseo no se usa en ninguna pantalla.
- **Sentence case** en títulos, botones y cabeceras: "Cuentas conectadas", no "Cuentas Conectadas". (Las cabeceras de tabla las pone en mayúsculas el skin, §5.7; el código sigue en sentence case.)
- Verbos concretos en botones: "Conectar cuenta", "Desconectar", "Publicar", "Sincronizar comentarios". Nunca "Enviar", "OK", "Aceptar" para acciones con consecuencia.
- Sin relleno ni disculpas: "No se pudo cargar la lista. Recarga la página o vuelve más tarde." — no "Lo sentimos, ha ocurrido un error inesperado".
- Nombrar por lo que el operador controla, no por cómo está construido: "cuenta conectada", no "social_connection"; "permiso de comentarios", no "instagram_manage_comments" (el scope técnico va en un `tag` como detalle, no como nombre).

### 7.2 Glosario (usar siempre la misma palabra)

| Concepto | Palabra en UI | No usar |
|---|---|---|
| tenant | **negocio** | tenant, cuenta, workspace, empresa |
| social_connection | **cuenta conectada** (la pantalla se llama «Tus redes») | conexión |
| earned mention | **mención** | post, publicación ajena |
| own media a monitorear | **contenido** / **Reel** | inbox, media |
| DM/comentario recibido | **mensaje** / **comentario** | thread |
| lead | **cliente interesado** (pestaña «Interesados» de Por responder) | lead, prospecto, contacto |
| creator | **creador** | influencer (salvo copy de marketing) |
| señal derivada | **señal** | evento, alerta (alerta = una señal que exige acción) |
| Fecha de verificación | "Verificada: …" | "Last verified" |

### 7.3 Consistencia verbo → resultado
El botón dice "Publicar" → el estado dice "Publicando…" (con `loading_spinner("sm")`) → el toast dice "Publicado". El botón dice "Desconectar" → el diálogo se titula "Desconectar cuenta" → el estado queda "Desconectada".

#### Cuentas de redes y WhatsApp (m-24854866)

| Situación comprobada | Estado visible | Acción |
|---|---|---|
| Cuenta activa | Conectada | Sin acción de recuperación |
| Cuenta que necesita reconexión o fue desconectada | Desconectada | Volver a conectar |
| Falta un permiso necesario para una función | Sin acceso | Volver a conectar y aceptar el permiso |

Estos son estados de presentación. `active` se muestra como «Conectada»;
`degraded` y `revoked`, como «Desconectada». `revoked` también puede resultar de
una desconexión voluntaria: no basta para afirmar que se quitó un permiso.
«Sin acceso» exige evidencia de permiso faltante, como `permission_missing` o
la evaluación de capacidades. No se inventa un motivo a partir de un error de red.
Durante la conexión se permite «Conectando…»; ante un valor desconocido,
«Sin verificar», sin mostrar el valor interno.

- Un solo verbo de recuperación: **Volver a conectar**.
- Aviso `warn` dentro de la pantalla, encima de lo guardado; conservar el contenido.
- Explicar el permiso faltante con un texto propio. Ayuda: «¿No tienes acceso a ese Facebook? Pide ayuda».
- WhatsApp: «Este arreglo lo hace el equipo de Qualify» y «Avisar al equipo de Qualify».
- En estos mensajes no se muestran «Meta», «token», estados técnicos ni códigos de error.
- Al confirmar la reconexión: «Listo: {cuenta} está conectada otra vez.». Solo se
  muestra tras confirmar el resultado; iniciar o cancelar el flujo no es éxito.

### 7.4 Empty states
Título = el hecho, en presente ("Aún no conectas ninguna cuenta", "Todavía no tienes clientes interesados"). Cuerpo = por qué importa + qué hacer, ≤ 2 frases. Si hay una acción que lo resuelve, es **el** botón `solid` de la página. **Única excepción:** si la cabecera de esa misma pantalla ya muestra un botón `solid`, el del estado vacío es `soft` (§12.5).

### 7.5 Errores
Qué pasó (en términos del operador) + qué hacer. Nunca el stack trace, nunca el código HTTP como único texto. Un mismo mensaje para todas las causas cuando la distinción no le sirve al operador (login: "Email o contraseña incorrectos." para todo — regla firmada, se conserva).

---

## 8. Accesibilidad (piso, no aspiración)

- **Contraste:** texto en pasos 11-12 sobre 1-3; `TEXT_FAINT` prohibido para texto informativo. Radix garantiza el ratio dentro de esas bandas en claro y oscuro **sobre fondos opacos**. **Sobre vidrio, el ratio lo garantiza el relleno, no Radix:** por eso el material claro no es el del Lab (dark-only) sino uno más lechoso — islas con blanco al 64 % (`--q-glass-fill`, `opacidad + 0.55`), tarjetas al 78 → 52 % (`--q-card-fill`), campos al 66 %, header al 90 % (en oscuro, el relleno del diálogo), diálogo al 88 % — y por eso el panel de página es opaco (§10.12): una tabla de 50 filas sobre vidrio es ruido. La verificación ≥ 4,5:1 en vidrio claro en todas las rutas es tarea del lote 6 (§9.3).
- **No color-solo:** P1. Sentimiento, salud, plataforma: siempre palabra.
- **Foco visible:** borde de 2 px en `var(--q-focus-ring)` (= `accent-11`) para todo, con ≥ 3:1 contra lo que lo rodea en claro y oscuro (m-25434920; el `accent-8` de antes daba 2,36:1 en claro). Los campos de texto y el selector usan `var(--q-field-ring)`: como el borde se ve siempre que alguien escribe, en claro es un paso más suave (`accent-10`, 3,0–3,1:1); en oscuro, dentro de una ventana y en la caja de respuesta (donde `accent-10` no llega a 3:1) es el mismo `accent-11`. Ninguna regla pinta el foco con otro color: usa una de las dos variables. Donde el contenedor recorta (una lista o una fila que se desplaza), el borde va por dentro (`outline-offset: -2px`). Sobre una foto o un video, el borde va sobre una banda de `--color-background`. Lo cuida `Qualify/test_window_focus.py`.
- **El foco al cerrar y al abrir:** al cerrar una ventana (Esc o su botón), el foco vuelve al botón que la abrió; si ese botón ya no está, va al del elemento vecino o al título de arriba. Si el botón sigue ahí pero está ocupado (el servidor aún trabaja), el foco lo espera y nunca pasa al botón de otro elemento: a los diez segundos, o al pulsar Tab, descansa en su propia tarjeta y vuelve al botón cuando se puede usar; pasados dos minutos se queda en la tarjeta. Si la persona se desplazó por la página mientras tanto, el foco vuelve sin mover la página. Lo hace un solo script para todas las ventanas (`Qualify/ui/window_focus.py`): una pantalla nueva no tiene que pedirlo. Al abrir un chat, el foco va a su título (`opens_chat` / `chat_heading`), nunca al campo de texto; con teclado y en pantalla ancha, el título además queda a la vista, debajo del encabezado.
- **Teclado:** todo lo interactivo es un botón/link/control Radix nativo (los diálogos atrapan foco y cierran con Esc). Un `rx.box` con `on_click` está prohibido: usa `rx.button variant="ghost"`. La cápsula del menú sigue al foco igual que al puntero (§4.2).
- **Semántica:** un solo `h1` por página (`page_header`); `section`/`empty_state` emiten `h2`, títulos de entidad en tarjeta `h3`; las cifras y el wordmark son `rx.text`, no headings (Radix `Heading` es `h1` por defecto — pasar siempre `as_=`). El sidebar es `<nav aria-label="Secciones">` con `aria-current="page"` (que además es lo que la cápsula lee para reposar), el cuerpo es `<main>`; callouts de error `role="alert"`; skeletons `aria-busy`; el spinner `role="status"` con `aria-label="Cargando"`; la cápsula, la etiqueta zen y el filtro SVG son `aria-hidden`. Verificado en `/design`: 1 h1, `nav` y `main` presentes.
- **Tamaño de toque:** `T.TAP` (44 px) de alto para todo lo que el dueño toca, en el celular y en cualquier pantalla táctil (N12). Se pone con `min_height=T.TAP`, que vale en todos los anchos: así están hoy los botones, selectores y campos pasados al estilo nuevo (§11.12). Las filas del menú de escritorio miden 32 px a propósito, y 44 en el cajón (§11.12-b); un bloque corto de la línea de tiempo tiene su propia excepción (§5.10.1). Cuando el control debe crecer solo en el celular (≤ 640 px) y en computador se queda como está, se usa la clase `q-tap-phone` (`assets/qualify.css`); los interruptores no la necesitan: en el celular su área de toque llega a 44 px sin cambiar el dibujo. Reemplaza el «≥ 32 px» que decía aquí. Ningún otro control mide 32 px, tampoco con ratón (§12.9-2). El kit pide 46 px (`--lq-control-height`); se registra pero **no** se adopta.
- **Movimiento:** `prefers-reduced-motion` cubre, pieza a pieza, lo que el vidrio añadió: la **cápsula** no viaja ni se deforma (el script la coloca en seco), la **luz del puntero** se apaga, el **brillo** de cápsula y etiqueta zen (`::after`) no barre, el **shimmer** del skeleton y el **sweep** de la barra de progreso se detienen, el drawer no desliza y el panel de progreso no funde. Y desde m-24840374 hay **apagado global**, el de la landing (§3.3.1): toda animación a 0,01 ms y sin retardo, toda transición a 0 s, y ni `.q-lift`, ni los botones, ni `choice_card` suben o se hunden. La única excepción es el aviso `.q-slow-hint`, que conserva sus 12 s porque no es movimiento.
- **Táctil:** la etiqueta zen y la luz del puntero no existen con puntero grueso — bajo un dedo no dicen nada.
- **Celular (N12):** en ≤ 640 px todo objetivo mide ≥ 44 × 44 px (filas del menú, botón del cajón, celdas de la barra inferior) y nada depende de `:hover`. La barra inferior (§4.4) es un segundo `<nav>` («Accesos rápidos») con texto siempre visible, `aria-current` en la celda activa y «Más» como botón con `aria-expanded`.
- **Idioma:** `rx.App(html_lang="es")` — verificado en el `<html>` emitido.

---

## 9. Cómo extender

### 9.1 Checklist para una pantalla nueva (o para migrar una)

1. `app_shell(page_header(...), page_body(...))`, con las recetas de §12. Sin `sidebar()` ni padding propio.
2. Ciclo de vida §6.1 con `callout`/`skeleton_*`/`empty_state`; espera según §5.4 (skeleton = carga, `loading_spinner` = trabajo).
3. Colores solo vía `T.*` y tonos. Si necesitas un color que no existe, primero pregúntate si es un tono nuevo (raro) o un uso nuevo de uno existente (casi siempre). **Cero hex, cero `rx.color(` en la página.**
4. Estados con `signal_pill`/`tone_badge`; identidad con `platform_badge`; etiquetas con `tag`.
5. Una sola acción `solid`. Verbos del glosario §7.2.
6. Cifras con `q-nums`; ids con `mono`.
7. Movimiento sólo con `T.SPRING`/`T.EASE` y las tres duraciones; elevación sólo `ELEV_*`, y sólo a través del sistema (`card`, clases `.q-*`): **ninguna página escribe `box_shadow=`, `backdrop_filter=` ni `text_shadow=`**. Si una tarjeta no hace nada al pulsarla, no se levanta. Vidrio ≤ 8 por pantalla, nunca en grids.
8. **No inventes un componente.** (Regla cambiada por el fundador el 2026-12-31.) Mira primero el catálogo (skill `qualify-ui`: necesidad → componente → listo, pendiente o descartado). Un *widget* que una pantalla ya usa sin regla (un `rx.select`, un `rx.table`, un chip casero) **se trae al sistema** — regla en §5, skin en `qualify.css`, ejemplo en `/design` — eso es migrar, y no crea por sí solo una primitiva. Una primitiva nueva en `Qualify/ui/` sale de una de dos fuentes: (a) **el kit**, en un lote que el fundador aprobó y con una pantalla real que lo use; o (b) **una receta que al menos 2 de nuestras pantallas ya repiten a mano**; no hace falta que el kit la traiga cuando solo reúne piezas que ya existen (§11). Lo que no existe ni en nuestras pantallas ni en el kit **no se crea**; un componente del kit que ninguna pantalla usa se descarta, no se porta. Un componente portado está terminado cuando está en `Qualify/ui/`, tiene muestra en `/design`, figura en el catálogo `qualify-ui`, se usa en al menos un flujo y se ve bien en claro, oscuro y 375 px. No cambian: paleta y tipografía nuestras, Radix para el comportamiento, los guards de CI, los límites de blur; `liquidos.css` y `liquidos.js` nunca se cargan enteros y el kit no se edita.
9. **Tu CSS va a la hoja de tu dominio (D10)**, no a `qualify.css`: `qualify-planner.css` (Planificador), `qualify-brand.css` (Brand Kit y creativo), `qualify-publish.css` (Publicar y catálogo), `qualify-inbox.css` (Contenido / inbox). `qualify.css` queda para tokens, puente, skin de Radix, shell y primitivas compartidas. Las hojas se registran en ese orden en `rx.App(stylesheets=…)` (`Qualify/Qualify.py`) y heredan todos los tokens. Se mueven bloques enteros, no se editan reglas al moverlas.
10. **Pasa el guard.** `Qualify/test_design_system_guard.py` (AST puro, corre en el gate offline de `just test`) recorre todo módulo `Qualify/*.py` fuera de `ui/` y de `styleguide_page.py` (la guía renderiza las escalas crudas a propósito; es el único archivo con permiso para `rx.color`) y falla ante: un literal hex como valor de un prop o dentro de `style={…}` (los hex que son *datos* — una paleta leída de un logo, el color de una campaña — no son estilo y pasan); `rx.color(` fuera de `ui/`; `rx.skeleton(`/`rx.spinner(`; `box_shadow=`/`backdrop_filter=`/`text_shadow=`. Los módulos que los lotes A–E aún no migraron están en `_PENDING`: **un lote saca sus archivos de la lista como parte de su definición de hecho, nunca se vuelve a añadir uno**, y `test_pending_list_is_honest` expulsa de la lista a cualquier archivo que ya esté limpio (y rechaza nombres que no existen). Un módulo nuevo nace fuera de `_PENDING` — es decir, nace limpio.
11. Ábrela en `/design` mentalmente: si tuviste que tocar una primitiva, muéstrala en `styleguide_page.py` y documéntala en §5.
12. `just lint` + `just test` (los tests puros no importan páginas; el compilador de Reflex es la prueba de que renderiza). Capturas claro / oscuro / 375 px en el PR.

#### 9.1.1 La deuda hecha a mano solo baja (CONS-6, m-25418604)

`Qualify/test_design_debt_guard.py` cuenta, en los mismos módulos de página, cuatro cosas que ya existen y que no deben crecer. El tope de cada archivo está en `Qualify/design_debt_caps.py`, una línea por archivo: `"catalog_page.py": (medidas, títulos, enlaces, medidas indirectas),`.

| Qué cuenta | Detalle | Qué usar |
|---|---|---|
| Medidas a mano | `width`, `height`, `min_*` y `max_*` con un número o con un texto en `px`, `rem`, `em`, `ch`, `vh`, `vw`, `dvh`, `dvw`, `svh`, `vmin`, `vmax` o `pt` (también dentro de `calc()`, `min()`, `clamp()`, de `style={…}` y `_hover={…}`, de `rx.cond`, de valores por tamaño de pantalla y de las dos ramas de una condición). No cuentan los porcentajes sueltos, `auto`, `fit-content`, `0` ni los tokens (`T.TAP`) | Un token de `Qualify/ui/tokens.py` o una pieza de `Qualify/ui/` |
| Títulos | `title_size=` en una llamada | `ui.page_header` sin `title_size` |
| Enlaces con botón | `rx.link` o `rx.el.a` con un botón como hijo directo | `ui.button_link` |
| Medidas indirectas | La misma medida cuando no está escrita directamente en la propiedad: en una variable, un valor por defecto, un argumento a una función de una página, algo importado de otra página, un diccionario de estilo guardado, `**{…}`, `_SIZES["sm"]`, lo que devuelve una función, una cuenta entre números o una unidad pegada a un valor (`f"{n}px"`). Cada lugar donde está escrita se cuenta una sola vez en toda la app, en su archivo, aunque se use muchas veces. Lo que viene de `Qualify/ui/` no cuenta | Un token de `Qualify/ui/tokens.py` o una pieza de `Qualify/ui/` |

- **El tope es exacto.** Si la cuenta sube, la prueba falla y dice en qué líneas. Si baja, también falla y pide «lower the cap to N»: se corrige el número en la misma línea, y la línea se borra cuando el archivo queda en cero.
- **Un tope nunca sube.** Se compara con el de `main`. Un archivo nuevo (una pantalla partida o renombrada) puede traer deuda si el total de esa regla no crece.
- **Una medida que de verdad hace falta** se define en `Qualify/ui/` (un token o una pieza) y la página la usa; no se escribe en la página.
- **Lo que no detecta:** copias de una pieza compartida (eso lo mira la prueba de abajo), un enlace armado con otra función o con el botón más adentro, medidas en `assets/*.css`, porcentajes y medidas que llegan por una `lambda`, un método, un bucle, un diccionario que se llena después, una instancia de clase u otras llamadas.
- **Dos PR en verde pueden romperla juntos** (los dos bajan el mismo tope): `just architecture-guard`, que `just merge` corre, ejecuta esta prueba sobre el PR combinado con el `main` del momento.

**Las piezas copiadas (m-25455919).** `Qualify/test_design_copies_guard.py` recorre los mismos módulos de página y falla si una arma a mano una pieza que ya existe. Sigue constantes, `rx.cond`, alias y lo que recibe una función `…button` de la página.

| Detecta | Qué usar |
|---|---|
| Cualquier `rx.alert_dialog` | `confirm_dialog` o `unsaved_dialog` |
| Botón o enlace con la flecha `arrow-left` o `chevron-left` | `back_link` (a un lugar) o `step_foot` / `step_back_button` (un paso atrás) |
| Botón que dice «Volver», o que empieza con «Atrás», «‹» o «Volver a» (salvo «Volver a» + infinitivo, que es repetir) | lo mismo |
| Aviso `callout(…, "error")` con su botón de reintentar al lado («Reintentar», «Intentar de nuevo», «Volver a intentar») | `retry_callout` |
| `rx.segmented_control.root` | `tab_strip` o `filter_row` de `choice_chip` |
| `rx.select.root` con «filter» en su valor o su manejador | `filter_select` |
| `rx.el.details`, `rx.el.summary` o un acordeón de una sola sección | `fold` |
| Las clases `q-empty`, `q-fold`, `q-step-foot`, `q-list-tabs` y `T.PAD_EMPTY` | la pieza |

- **Una excepción** se anota en `_ALLOWED`, por archivo y función, con su regla y su motivo (§12.10). Si ya no coincide, la prueba falla.
- **No detecta:** un botón hecho con otra cosa (`rx.box(on_click=…)` o una función de `Qualify/ui/`); un icono o un texto que llega del estado, de una `lambda`, un bucle o un método; una confirmación hecha con `rx.dialog`; un reintento que no está junto al error, o un error que no es `callout(…, "error")`; un filtro sin «filter» en el nombre; un plegado hecho con `rx.cond` (como `more_options`); un atrás o un reintento con otras palabras («Regresar», «Probar otra vez») o un «Volver a» + palabra terminada como infinitivo; un acordeón de una sección repartido (`*`) desde un nombre o una comprensión; un vacío o un pie con clases propias.
- Cada pieza exportada por `Qualify/ui/` debe tener su muestra en `/design` (`test_design_system_guard.py`, con sus excepciones en `_NO_SAMPLE_NEEDED`).

### 9.2 Cómo cambiar el sistema
- **Acento/gris/radio Radix/modo por defecto:** `rxconfig.py`. Un cambio. El tinte del material sigue al acento solo.
- **El material (blur, opacidad, saturación, radio de isla, edge, refracción, frecuencia, profundidad):** los diales `--q-lab-*` en `assets/qualify.css` (y `LAB_REFRACTION`/`LAB_FREQUENCY` en `ui/layout.py` para los dos que viven en el filtro SVG). Se mueven en el Glass Lab del kit y se copian; no se aproximan.
- **Radios de card/control, curvas, sombras, rellenos por rol y tema:** el puente «Liquid Glass: token bridge» en `assets/qualify.css`.
- **El aspecto de un componente Radix:** su bloque en «Liquid Glass: Radix skin», con diff contra `reference/liquid-glass/…/liquidos.css`. Nunca se edita el kit.
- **Fuentes, gutter, foco:** `assets/qualify.css`. Un cambio.
- **Mapeo tono → escala, plataforma → color, zona → tinte:** `Qualify/ui/tokens.py`.
- **Una regla nueva de componente:** regla en §5 + skin o primitiva mutada + ejemplo en `/design` (+ el guard, si la regla es prohibitiva).
- Después de cualquier cambio: abrir `/design` en claro y oscuro.

### 9.3 Deuda conocida (ordenada)

Cerrado por el lote 0 (2026-10-08): el tooltip zen que nunca se veía (ahora etiqueta de vidrio, §4.2); la receta de tarjeta plana de v2 (`card` es material); el `_CARD` dict de vitrina y el `rx.card` de clarity pasan a los lotes A (están en `_PENDING` del guard, que los expulsa cuando queden limpios); la ausencia de un enforcement (guard).

Abierto:

1. **`liquidos.css` no se carga, por diseño** (D2, §3.4). Consecuencia: cada componente del kit que se quiera usar hay que redibujarlo en el skin; lo que el kit tiene y el skin aún no cubre (check/radio, tabs, separator, `lq-tilt`/`lq-reveal`) **se ve Radix crudo** hasta que un lote lo necesite y lo traiga (regla §9.1-8). El JS del kit (ripple, sheen) tampoco: sólo la luz del puntero está portada, en `glass-nav.js`.
2. **Presupuesto de `backdrop-filter`.** El shell con sesión ya gasta 7 (6 islas + header). Un overlay abierto son 8; una página con vidrio propio se pasa. Medición por ruta pendiente (lote 6); la regla «nunca en grids» hay que comprobarla en planificador, borradores y catálogo (`.q-kind-chip--glass` ya lleva un blur de 6 px por tile).
3. ~~**`prefers-reduced-motion` no es global**~~ — cerrado por m-24840374 (2026-11-16): apagado global como el de la landing (§3.3.1, §8).
4. **Venv compartido con reflex 0.9.7 mientras `uv.lock` pide 0.9.12.** El skin se verificó en 0.9.7; las clases `.rt-*` de Radix Themes que el skin selecciona pueden cambiar entre versiones. No se sincroniza en worktrees (trampa documentada en `CLAUDE.md`); el upgrade se decide fuera de esta migración y obliga a repasar `/design`.
5. **Contraste sobre vidrio claro** sin verificar ruta a ruta (lote 6).
6. **Duraciones:** `--lq-duration` (420 ms) está en el puente como registro, pero `--q-dur*` siguen en 140/240/380 ms. El plan (D7) hablaba de escalarlas; hoy no se hace. Decidir si se adopta o se retira del puente.
7. **`head_components` muertos** (react-helmet no inyecta en dev, D11): `deck-drag.js`, `rank-drag.js` y el atajo `⌘ .` siguen declarados allí; `glass-nav.js` ya se carga desde `sidebar()`. Tarea aparte.
8. **Verificación visual de páginas de negocio con sesión real**: `/design` y `/login` se verifican sin sesión; las páginas tras `require_login` se verifican por render de componentes (misma `app_shell`), no con una sesión viva.
9. Toasts (`rx.toast`) adoptados en `/inbox` (2026-08-25); el resto de confirmaciones transitorias siguen como callouts persistentes. Migrarlas según §5.4 cuando se toquen.
10. Fuentes desde Google Fonts: mover a `assets/fonts/` (self-host) si se quiere evitar la dependencia externa en producción.

---

## 10. Decisiones y su porqué

### 10.1 Acento `teal`, gris `slate` (antes: `violet`, gris por defecto)
- Violeta era el acento por defecto del scaffold y hoy es el color genérico del "SaaS con IA"; además chocaba con `purple` (TikTok) y con `violet` (interés de lead), de modo que el acento no significaba nada.
- Teal está lejos de los tres tonos semánticos (grass/amber/tomato), del info (blue) y de las plataformas (pink/purple/blue), así que "acento = acción/marca" no compite con ningún otro significado.
- Slate es un gris frío que mantiene el verde semántico inequívoco (sage habría teñido de verde los neutros).
- Es un token: si el fundador decide otro color de marca, es una línea en `rxconfig.py`. **Confirmado el 2026-10-08 al adoptar el kit:** teal/slate se quedan; el tinte del vidrio es el acento.

### 10.2 IBM Plex Sans + Plex Mono
- Necesitábamos una familia con mono hermano y buenos numerales tabulares: la UI está llena de `@handles`, ids, cifras y timestamps, y el producto es "señales y métricas". Plex resuelve las tres cosas con una sola familia y una sola decisión.
- Se descartó Inter (default de todo el mundo, sin mono hermano) y una display serif (no aporta a una consola operativa; sería decoración, P4).
- Coste: una dependencia externa a Google Fonts (§9.3-10). Reafirmada en 10.11.

### 10.3 Sin sombras (v1 — superada)
- En v1 las tarjetas se distinguían por borde + fondo gray-2 y la sombra era exclusiva de lo que flota sobre la página. v2 la convirtió en «una sola sombra de reposo + ascenso reservado» (10.7); v3 pone las dos sombras del kit en ese mismo par (10.12). La idea que sobrevive: **la elevación significa algo**; lo que cambió es el valor, no la regla.

### 10.4 Primitivas mínimas, Radix directo para el resto
- Solo se envolvió lo que porta una regla Qualify (tono, variante-por-categoría, gutter, forma de estados). Envolver `rx.button` o `rx.input` sin regla habría creado una API paralela sin valor. v3 lo lleva más lejos: Radix directo **recibe el material por skin global**, así que la primitiva sigue sin hacer falta (10.9), y §9.1-8 fija de dónde puede salir una primitiva nueva.

### 10.5 `/design` sin login y sin enlace en el sidebar
- No contiene datos de tenant y sirve a quien construye pantallas, no al operador. Estar fuera del sidebar evita confundirlo con producto. Es también el único archivo que puede llamar `rx.color` (muestra las escalas crudas).

### 10.6 Migración en el mismo cambio
- Un design system que solo existe en un doc y en una carpeta nueva no cambia nada. Se migraron las 8 páginas para que la próxima pantalla copie del código vigente, no del viejo. La migración Liquid Glass sigue el mismo principio, por lotes de dominio (plan §4).

### 10.7 Islas flotantes y muelle (propuesta C, elegida 2026-08-19)

Se prototiparon tres menús — dos planos con tinte, un ciclo numerado en tres etapas, e islas flotantes — y se eligió el tercero. Lo que se compró con esa elección, y por qué:

- **La separación la hace el aire, no una línea.** Un sidebar con reglas horizontales pide una jerarquía que este menú no tiene (ninguna zona manda sobre otra). Bloques separados por hueco agrupan igual de bien sin inventar orden.
- **El muelle es la firma.** El colapso del rail es el movimiento más frecuente de la app, así que es el que define cómo se siente. En v3 la curva es la del kit (10.13), la regla no cambia: se extiende a todo lo que cambia de tamaño o forma; lo demás se queda en `ease`.
- **La etiqueta se revela con máscara.** Un fundido dice «apareció»; una máscara dice «estaba ahí detrás del icono».
- **La elevación gana significado al restringirla.** El reposo es una sola sombra baja y el ascenso al hover está reservado a `card(interactive=True)`.
- **Lo que se descartó:** la numeración de etapas de la propuesta B y su panel flotante al hover en zen — que v3 acabó recuperando como etiqueta de vidrio (§4.2), una vez que el drawer móvil quedó decidido.

### 10.8 Liquid Glass: el kit pone el material, la paleta es nuestra (D1/D2, fundador 2026-10-08)
- El encargo fue «migrar al kit respetando nuestra paleta». El kit vale por el **material** (vidrio, relieve, brillo, movimiento); sus colores (violeta `#8b7cff`, cian `#51d7ff`, Inter) no son parte de su valor y chocarían con todo lo decidido en 10.1 (el violeta volvería a confundirse con TikTok). Resultado: el puente `--lq-*` (§3.4) escribe los tokens del kit **mapeados a Radix** y `rxconfig.py` sigue siendo el único sitio donde se cambia un color.
- **`liquidos.css` no se carga** (enmienda al ejecutar el lote 0): sus resets son dark-only y pelearían con Radix, y sus clases apuntan a HTML que Reflex no emite. Se vendoriza como fuente para diffs y cada componente se redibuja sobre Radix. Un design system con dos hojas que se pisan no es un sistema.

### 10.9 Radix sigue dando el comportamiento; el kit, el material (D1)
- Reescribir 184 botones / 70 selects / 19 diálogos con el HTML del kit rompería eventos y estado de Reflex, el focus trap, Esc, el autocompletado del login (fallo firmado §6.1) y la a11y que ya tenemos. Se re-skinea vía CSS sobre `.rt-*`; las primitivas `ui.*` emiten las clases `q-*`. El propio kit documenta que su valor es `lq-glass`, no sus controles.
- Por lo mismo, de `liquidos.js` no entra nada: tabs, dialog, toast y reveal del kit duplicarían Radix, Sonner y React y romperían foco y estado (D8). Sólo se porta lo que es puro DOM delegado (la luz del puntero, en `glass-nav.js`).

### 10.10 Oscuro por defecto; claro sigue (D3)
- El kit es dark-first y el material se definió en su Glass Lab, que es dark-only: el oscuro es el material «de fábrica». Por eso `appearance="dark"` en `rxconfig.py` (fundador, 2026-10-08).
- El claro **no se abandona**: el operador entra entre tareas a plena luz. Tiene su propio material (mismos diales, blanco más lechoso, §3.4) definido como variables por tema, no como un tema aparte. Forzar sólo oscuro habría sido renunciar a la mitad de los usos.

### 10.11 IBM Plex se queda; Inter no entra (D4)
- 10.2 sigue vigente: el producto es cifras y `@handles`, y Plex da mono hermano y numerales tabulares. Inter es el default del kit, no parte de su valor.

### 10.12 Material por rol y panel opaco (D5/D6)
- `backdrop-filter` se paga por elemento y por píxel. 72 `card` y las grids de tiles en vidrio pleno se arrastrarían en portátiles y móviles. De ahí tres materiales: *island* (vidrio con blur: sidebar, overlays, header sticky), *card* (relieve translúcido **sin** blur) y *control* (relieve). Nunca blur en grids; ≤ 8 por pantalla.
- **El panel principal es opaco** (`--color-panel-solid`), con el suelo asomando por los bordes y vidrio sólo en el header sticky — patrón macOS (sidebar translúcido, contenido opaco). La alternativa (panel frosted, más fiel al kit) perdía legibilidad con tablas y formularios: una tabla de 50 filas sobre vidrio es ruido.

### 10.13 Movimiento: las dos curvas del kit (D7)
- `--q-spring := --lq-ease-spring`, `--q-ease := --lq-ease`. Un cambio en dos tokens y todo el sistema (zen, lift, drawer, stepper) adopta la firma del kit. Dos curvas siguen siendo dos curvas (P8); las tres duraciones no cambiaron (§9.3-6). La cápsula del menú es la única pieza con curvas propias: son la coreografía del dock, medida, y no se generalizan.

### 10.14 Scripts: dentro del componente, no en `head_components` (D8/D11)
- Medido 2026-10-08: `head_components` pasa por react-helmet y no inyecta nada en el build de desarrollo. Un script del navegador se carga con `rx.el.script(src=…, async_=True)` dentro del componente que lo necesita (`glass-nav.js` en `sidebar()`), con guard `window.__q*` para no correr dos veces, delegado al documento y re-asentado ante mutaciones, porque Reflex remonta el sidebar en cada ruta.

### 10.15 Enforcement = test estático (D9) y la regla de espera (D12)
- «SIEMPRE enforzar»: una regla que no falla en CI no es una regla. `Qualify/test_design_system_guard.py` (mismo patrón que `test_object_store_sanctity.py`) prohíbe en las páginas hex, `rx.color(`, sombras/vidrio a mano y `rx.skeleton`/`rx.spinner`. `_PENDING` sólo encoge, y un archivo limpio es expulsado de ella automáticamente: la lista no puede pudrirse.
- **Skeleton = carga de contenido; spinner = trabajo en curso** (fundador, 2026-10-08): un spinner sobre una lista vacía no dice nada; un skeleton con la forma del contenido sí. Y un skeleton sobre un scraping engañaría: ahí no hay forma todavía, hay trabajo. Enforzado por el mismo guard.

### 10.16 Una hoja CSS por dominio (D10)
- Cinco equipos en paralelo no pueden compartir un archivo de 2.000 líneas sin conflictos. `qualify.css` conserva lo compartido (tokens, puente, skin, shell, primitivas); planificador, brand, publish e inbox tienen la suya, registradas en orden tras la base. Se movieron bloques enteros sin editar reglas, para que el diff de la partición fuera verificable.

### 10.17 Los diales del Glass Lab son el contrato (D14)
- Un design system con un «builder» pero sin registro de qué se eligió no es reproducible. Cada dial del Lab es un token `--q-lab-*` (y dos constantes en `layout.py` para el filtro SVG); las fórmulas son las del Lab (`builderCss`), no una aproximación. Para cambiar el material: mover los diales en el Lab, copiar los números. Los diales son el contrato entre UX y código.
- Y una decisión de alcance que vino con el kit (D13): **el calendario del planificador se conserva** (semanal por horas); el del kit es un selector de mes de un solo día. Lo que migra es la piel — cuadrícula, celdas y chips sobre el material *card* (lote C).

### 10.18 Barra inferior en el celular: un patrón nuevo, opaco y con los mismos nombres (decisión 5, 2026-10-23)
- **Por qué existe:** el dueño usa Qualify con una mano entre clientes (`perfil-cliente-pyme.md` §5); detrás de ☰, lo de todos los días cuesta dos toques y un estirón del pulgar. El fundador decidió la barra (decisión 5) y que se documentara aquí antes de construirla (§4.4). Es la excepción explícita a «no inventes un componente» (§9.1-8): la abre una decisión del fundador, no la repetición en pantallas, y no sienta precedente.
- **Por qué opaca y no de vidrio:** el contenido se desplaza por debajo y los textos de la barra tienen que leerse igual sobre cualquier foto; el presupuesto de `backdrop-filter` ya está casi lleno en el shell (§9.3-2). Misma razón que el panel opaco (§10.12).
- **Por qué los mismos nombres, iconos, rutas y contadores que el sidebar:** N1 (un nombre por lugar) y N11 (lo pendiente se cuenta donde se resuelve). Una segunda fuente de rutas o de cifras se desincronizaría con la primera; la barra solo lee las de `layout.py` y `PendingState`.
- **Por qué 640 px:** es el punto donde el sidebar ya es cajón; con otro corte convivirían dos navegaciones.

### 10.19 Marco de paso a paso: la anatomía del cajón para todo asistente (PASOS-1, fundador 2026-10-25)
- **Por qué existe:** el fundador lo pidió así (2026-10-24): «ir atrás (no existen)», «saber en qué paso estamos», «las opciones de continuar ocultas abajo del todo». La revisión encontró que diez flujos repiten a mano la misma receta, el contador y la fila Atrás · Siguiente, y que ninguno la deja a la vista. Cumple la condición (a) de §9.1-8, que la receta se repita en dos pantallas o más, y lo aprobó el fundador.
- **Por qué no es un componente inventado:** reusa la anatomía del `drawer` (cabeza y pie fijos), la isla opaca de la barra inferior y `.q-page-header`. No trae colores, curvas ni materiales nuevos.
- **Por qué el pie reemplaza la barra inferior en el celular, en vez de apilarse:** dos islas abajo le quitan alto al contenido justo en el celular y ponen dos botones grandes al alcance del pulgar que hacen cosas distintas. Mientras dura un asistente, lo que importa es seguir o salir, y la salida está en la cabeza.
- **Por qué «Seguir después» lleva a Inicio:** una sola regla en todos los asistentes (N2). Inicio es donde aparece lo que quedó a medias.
- **Columnas según el espacio, no la ventana (m-25418625):** una pantalla de paso a paso que pone dos columnas las decide por el ancho de su contenedor (`@container`), porque el panel de sugerencias le quita 360 px. En «Crear publicación» son dos desde 50 rem (`.q-cr-host`); por debajo, una. El aviso con botón (`.q-cr-flag`) sigue la misma idea con su propia caja. Cada paso dice su título una vez: la tarjeta no repite el `h1`.

### 10.20 Siete decisiones de consistencia (fundador, 2026-12-27)

> **Decididas y construidas las siete.** Salen de la épica m-25418600 ([`epica-consistencia-pantallas.md`](epica-consistencia-pantallas.md) §4).

| # | Decisión | Qué regla reemplaza | Quién la construye |
|---|---|---|---|
| 1 | **El botón relleno conserva la letra blanca sobre un verde más oscuro:** paso 11 en claro (4,56:1) y paso 8 en oscuro (4,89:1) | El degradado accent-9 → 10 → 8 que tenía §5.5, donde el blanco queda entre 2,36 y 3,46:1 en claro y entre 2,64 y 4,89:1 en oscuro | **Construida:** CONS-4 (m-25418608) |
| 2 | **La opción activa del menú va en gris 12**, no en verde: la cápsula ya marca cuál es | «acento + peso 600» de §11.2 y «accent-11 para nav activo» de §3.1 | **Construida:** CONS-3 (m-25418607) |
| 3 | **El botón que se repite en una lista es `soft`.** Queda un solo relleno por pantalla | §11.12-k, que ponía «Revisar» relleno en cada tarjeta de Por aprobar | **Construida:** CONS-16 (m-25418620) |
| 4 | **«Nueva publicación» en Tu semana se llama «Programar publicación»** | El texto del botón de la cabecera de Tu semana; este documento no lo fijaba | **Construida:** CONS-17 (m-25418617) |
| 5 | **En el computador, la columna de un formulario va a la izquierda**, alineada con el título | La costumbre de centrar la columna, que este documento no fijaba: Tu marca (`brand_minimal.py:1218`) y Crear (`content_generator.py:7005`) | **Construida:** CONS-12 (m-25418614); lo que sigue a todo el ancho, en §12.8 |
| 6 | **En el tema claro, el texto verde y el ámbar usan el paso 12.** Sin colores nuevos | El paso 11 como texto de esos tonos en claro (§3.1). En oscuro el paso 11 se queda | **Construida:** CONS-5 (m-25418609) |
| 7 | **Los precios en los chats se escriben «$45.000 COP»**, como en el resto de la app. El monto y el código van unidos con un espacio de no separación | «COP 45.000», que hoy sale en los chats; este documento no lo fijaba | **Construida:** m-25418785, con `qualify_shared.money.format_price` |

---

## 11. Rediseño: organizar la app como una consola de paneles, sin perder el vidrio (m-25240445)

> **Estado:** propuesta de la historia 1 de la épica m-25249764 «Rediseño de la interfaz al
> estilo de Copilot Studio», **pendiente de aprobación del fundador**. La construye la historia 2
> (m-25249765). Decisión del fundador (2026-12-05): **se queda el vidrio líquido** (§3.4, §10.8)
> y se **organiza la app** como Copilot Studio — navegación fija a la izquierda, un área de trabajo
> limpia hecha de tarjetas, el asistente en un panel de conversación al lado de lo que se edita,
> tipografía y espacios sobrios. Copilot Studio es **referencia de organización y nada más**: ni
> su marca, ni sus logos, ni sus nombres, ni sus iconos entran a la app ni a los textos.
>
> Maquetas (estáticas, no son código de la app):
> [índice](mockups/rediseno-copilot-glass/index.html) ·
> escritorio 1440 px: [Crear publicación, panel abierto](mockups/rediseno-copilot-glass/escritorio-crear.html?panel=abierto) ·
> [panel cerrado](mockups/rediseno-copilot-glass/escritorio-crear.html?panel=cerrado) ·
> [menú contraído](mockups/rediseno-copilot-glass/escritorio-crear.html?menu=contraido) ·
> [Por responder › Mensajes](mockups/rediseno-copilot-glass/escritorio-por-responder.html) ·
> celular 375 px: [Crear publicación](mockups/rediseno-copilot-glass/celular-crear.html) ·
> [Por responder › Mensajes](mockups/rediseno-copilot-glass/celular-por-responder.html) ·
> **[todos los componentes en sus estados](mockups/rediseno-copilot-glass/componentes.html)** (claro y oscuro).

**Qué extiende y qué no toca.** Todo lo de §1–§10 sigue vigente: P1–P11, el material por rol
(§3.4), el panel de página opaco (§10.12), la barra inferior del celular (§4.4), el marco de paso
a paso (§4.5), el presupuesto de ≤ 8 superficies con `backdrop-filter` (§4.3-6) y los nombres del
menú (N1). Esta sección **añade tres cosas**: una tercera columna (el panel de sugerencias), una
regla de cómo se ordena el área de trabajo, y la lista de componentes que cada patrón necesita.

**Regla nueva sobre componentes (fundador, 2026-12-05, encargo de m-25240445):** lo que en las
pantallas se arma a mano y debería ser un componente, **se vuelve componente**. §9.1-8 ya recoge esta
regla: una receta nuestra pasa a primitiva cuando ≥ 2 pantallas la repiten, sin que el kit la
traiga, si solo reúne piezas que ya existen (tokens, materiales, primitivas); un componente del
kit entra por un lote aprobado y con una pantalla real que lo use. Lo que no exista ni en las
pantallas ni en el kit sigue sin inventarse. Cada
patrón de abajo dice **qué componente lo lleva**: existente (`Qualify/ui/…`) o **NUEVO** (nombre
propuesto; el nombre final lo fija `reflex-ui-engineer`).

**Regla de la galería (fundador, 2026-12-05):** Todo componente nuevo de `Qualify/ui/` se muestra en `/design` en el mismo PR; `test_design_system_guard.py` lo exige. `/design` es la página que muestra todos los componentes, ordenada como la galería estática: Fundamentos, Botones y señales, Formularios, Tarjetas, Navegación, Sugerencias, Estados y Conversación. [`componentes.html`](mockups/rediseno-copilot-glass/componentes.html) es el objetivo de los componentes nuevos de esta sección: cada uno pasa a `/design` cuando la historia 2 (m-25249765) lo construye.

### 11.1 Las tres columnas

```
  escritorio ≥ 1280 px (maqueta a 1440)
  ┌──────────┐ ┌──────────────────────────────────────┐ ┌───────────────────┐
  │ menú     │ │ Título de la página      [acción][✦] │ │ ✦ Qualify te      │
  │ (vidrio, │ │ subtítulo                            │ │   sugiere      [×]│
  │  fijo)   │ ├──────────────────────────────────────┤ ├───────────────────┤
  │          │ │ ┌────────┐ ┌────────┐ ┌────────┐     │ │ tarjetas de       │
  │          │ │ │ tarjeta│ │ tarjeta│ │ tarjeta│     │ │ sugerencia        │
  │          │ │ └────────┘ └────────┘ └────────┘     │ │ (se desplazan     │
  │          │ │ área de trabajo (panel opaco)        │ │  solas)           │
  └──────────┘ └──────────────────────────────────────┘ └───────────────────┘
     232 px            el resto (≥ 560 px)                    360 px
```

| Ancho de ventana | Menú | Trabajo | Panel de sugerencias |
|---|---|---|---|
| ≥ 1280 px | 232 px, o 72 px contraído (zen, §4.2) | el resto, tope `T.CONTENT_MAX` | columna fija de 360 px a la derecha |
| 900–1279 px | **se contrae solo a 72 px mientras el panel está abierto** (vuelve como estaba al cerrarlo; no cambia `NavState.zen`) | el resto (≈ 560 px a 1024) | columna de 360 px |
| 641–899 px | 72 px | todo el ancho | hoja desde abajo, como en el celular |
| ≤ 640 px | barra inferior + «Más» (§4.4) | todo el ancho | hoja desde abajo que **no tapa** el trabajo (§11.4) |

Las tres columnas son **hermanas** dentro de `.q-ground`, separadas por `T.GAP`: el panel de
sugerencias nunca flota encima del trabajo en escritorio, lo empuja.

### 11.2 Navegación lateral

- **Escritorio, abierta (232 px) y contraída (72 px):** la de §4.2 sin cambios de nombres, orden,
  zonas ni comportamiento (cápsula, etiqueta zen, ⌘ .). Fija: el menú no se desplaza con la página.
- **Cambio propuesto — una sola isla en vez de seis.** Hoy el menú son 6 islas con vidrio, y eso
  gasta 6 de las 8 superficies con `backdrop-filter` (§9.3-2). Copilot Studio ordena su menú como
  **una sola columna** con grupos separados por aire. Propuesta: **una isla de vidrio** que
  contiene los mismos grupos; el aire entre grupos sigue separando (P4) y las zonas «Atiende» y
  «Publica» conservan su lavado alfa 3 como banda interna redondeada (`T.RADIUS_CONTROL`) con su
  línea alfa 6 (§4.2, regla 1). La cápsula pasa a ser **una** que recorre todo el menú. Resultado:
  el shell baja de 7 a **2** superficies con blur (menú + header), y caben el panel, un overlay y
  margen. Alternativa si el fundador prefiere las seis islas: se quedan, y el panel de
  sugerencias **no** lleva blur (ver §11.4); el presupuesto queda en 7 + overlay = 8, al límite.
- **Celular:** sin cambios (§4.4 barra inferior de 4 accesos + «Más», que abre el cajón).
- **Exactamente una entrada encendida** (`qualify-ux` §5c): `aria-current="page"` + gris 12 + peso
  600 + la cápsula (§10.20-2, CONS-3). `/conversations` redirige a `/responder?tab=mensajes`: se enciende **«Por responder»** y el
  título es «Por responder» (N1), nunca «Conversaciones».

| Componente | Estado |
|---|---|
| `sidebar()` (`Qualify/ui/layout.py`) | existente; **cambia** si se aprueba la isla única: `_island` deja de repetirse por zona y pasa a `_nav_group` (bandas internas) |
| `_bottom_bar()`, cajón móvil (`NavState`) | existentes, sin cambios |
| `glass-nav.js` | existente; **cambia**: una cápsula por menú, no por isla |

### 11.3 Área de trabajo con tarjetas

- El trabajo es el **panel de página opaco** de siempre (§10.12) con `page_header` (vidrio sticky)
  arriba. Dentro, **todo bloque es una tarjeta** (`card`, material *card*, sin blur) sobre el
  panel; nunca texto suelto sobre el panel salvo el encabezado y los títulos de sección.
- **Orden fijo de arriba abajo:** (1) aviso persistente si lo hay (`callout`, §6.1); (2) lo que el
  dueño tiene que hacer ahora (la tarjeta con la acción `solid`); (3) lo demás, agrupado en
  `section` con `h2`. Una sola acción `solid` por pantalla (P3) — **contando el panel de
  sugerencias**: el panel nunca tiene botón `solid` (§11.6).
- **Cuadrícula de tarjetas:** columnas de mínimo 18 rem (`repeat(auto-fill, minmax(18rem, 1fr))`),
  separación `spacing="4"` (16 px); una columna en ≤ 640 px. Nunca vidrio dentro de la cuadrícula
  (§3.4). Las tarjetas que se pulsan son `card(interactive=True)` o `choice_card`; las demás no
  suben.
- **Ancho de lectura:** un formulario o un paso de asistente no pasa de **45 rem** (720 px) aunque
  el panel sea más ancho: las líneas largas cansan y el botón principal queda lejos del campo.
  Las cuadrículas sí usan todo el ancho.

| Componente | Estado |
|---|---|
| `app_shell`, `page_header`, `page_body`, `section`, `card`, `choice_card`, `stat_card` | existentes |
| `card_grid(*cards, min_col="18rem")` | **NUEVO** (`primitives.py`): la cuadrícula que hoy cada pantalla arma con `rx.grid` + `rx.breakpoints` a mano |
| `page_body(..., width="read")`, `step_frame(..., width="read")` | **existentes** (CONS-12, m-25418614): columna de 45 rem a la izquierda (`--q-read-max`, `T.READ_MAX`), §12.8. Por defecto, `full` |

### 11.4 Panel de sugerencias («Qualify te sugiere»)

> **Pendiente de aprobación del fundador: el alcance.** El panel es **solo interfaz**: un lugar
> fijo y plegable que **reúne la ayuda con IA que cada pantalla ya tiene** — «Sugerir respuesta»
> en los mensajes (`reply_box_vm.SUGGEST_LABEL`), las ideas y versiones de «Crear publicación»
> (Motor de Ángulos, ADR 32), y el aviso de «Pedir más a Qualify» cuando se acaban las creaciones
> (`ask_more_ui.py`). **No es un chat libre con la IA**: no hay cuadro para escribirle. Si el
> fundador quiere un chat libre, es otra historia con su propio costo y medición (`qualify-measure`).

**Nombre en pantalla.** Título «Qualify te sugiere»; el botón que lo abre, «Sugerencias». Dice lo
que el dueño recibe (ideas que él decide usar) y no insinúa que Qualify actúa solo (N13). Nunca
«asistente», «copiloto», «IA» como nombre, ni «chat con la IA».

**Qué hay dentro.** Solo lo de la pantalla abierta, en tarjetas de sugerencia. Cada una: el ✦ y
la escala iris del rol «hecho con IA» (`T.AI_SCALE`, §3.1) en la etiqueta, el texto sugerido, y
**un botón `soft`** que lo **lleva al trabajo** («Usar esta respuesta», «Usar esta idea») más
«Otra sugerencia» (`ghost`). Usar nunca envía ni publica: llena el cuadro o el paso, y el dueño
revisa y toca el botón principal de la pantalla. Una pantalla sin ayuda con IA **no muestra ni el
panel ni el botón** «Sugerencias».

**Abrir y cerrar.**

- El botón «Sugerencias» (icono `sparkles` + palabra, con contador si hay sugerencias nuevas) va
  en las acciones de `page_header`, a la izquierda del toggle de modo; en un asistente, en la
  cabeza del paso (`step_head`), junto a «Paso N de M». **En el celular no hay botón en el
  encabezado: el botón es la franja plegada de la hoja** (abajo, al alcance del pulgar). `aria-expanded` y
  `aria-controls` hacia el panel. Atajo de teclado `⌘ /` (como `⌘ .` del menú).
- El panel tiene su ✕ «Cerrar sugerencias» arriba a la derecha (44 × 44). Esc lo cierra **si el
  foco está dentro**. Al cerrar, el foco vuelve a «Sugerencias».
- **Abierto o cerrado se recuerda por sesión en el servidor** (como `NavState.zen`, §4.2): nada en
  el navegador. **Por defecto** (pendiente del fundador): abierto en escritorio en las pantallas
  que tienen sugerencias; en el celular siempre empieza plegado.
- Abrir no roba el foco: el panel **no es modal** (es un `<aside aria-label="Sugerencias de
  Qualify">`, landmark complementario), el trabajo sigue usable al lado. Por eso **no** es el
  `drawer` (modal, con fondo y focus trap).

**Escritorio (≥ 900 px): columna lateral.** 360 px a la derecha, alto completo, mismo radio
(`T.RADIUS_ISLAND`) y sombra (`T.ELEV_ISLAND`) que el panel de página. **Material: opaco**
(`--color-panel-solid`, como el panel de página y la barra inferior, §10.12 y §10.18): adentro hay
texto largo que se lee —respuestas, ideas— y sobre vidrio un mensaje largo es ruido; además no
gasta presupuesto de blur. Para que se lea como pieza del vidrio y no como otra página: su
cabecera lleva el **lavado iris alfa 3 con línea alfa 6** (el mismo recurso que las zonas del
menú, §4.2), y el borde es `--q-glass-edge`. Abre con muelle (`T.SPRING`, `T.DUR_SLOW`) creciendo
de 0 a 360 px mientras el trabajo se estrecha; con movimiento reducido, cambio seco.

**Celular y ventanas < 900 px: hoja que no tapa el trabajo.** No es el `drawer(side="bottom")`
(§5.8), que es modal y oscurece la página. Es una hoja **acoplada** encima de la barra inferior
(o del pie del paso a paso, §4.5), con tres alturas:

1. **Plegada (por defecto):** una franja de 52 px que es el botón «✦ Qualify te sugiere · 2»
   (toda la franja es el objetivo, ≥ 44 px). Se lee siempre; no tapa nada porque el panel de
   página reserva su alto (como `--q-bottom-bar-h`).
2. **Media:** hasta el **45 % del alto** (`45dvh`). El trabajo de arriba **se achica, no se
   tapa**: el panel de página reserva el alto de la hoja y se desplaza solo para dejar a la vista
   el campo con el foco (o el cuadro de respuesta). Es la altura con la que abre.
3. **Sin altura completa:** a propósito. Si la sugerencia necesita más lugar, se desplaza por
   dentro. Así siempre se ve lo que se está editando y el botón principal.

Material opaco, radio 32 px arriba, asa visible de 36 × 4 px (decorativa) y el ✕. Abrir y cerrar:
tocar la franja, el ✕, Esc o el «atrás» del celular (que cierra la hoja antes de salir, N5). La hoja abierta suma una entrada del historial en la misma dirección; ese «atrás» y el que la devuelve al plegar son nuestros y el enrutador no los ve (`ASSIST_POP_HOOK`, en la cabecera de la página para escuchar antes que él): si lo viera, recargaría la página y se perdería lo escrito. Si la hoja se va abierta (Guardar, Cancelar), se devuelve la entrada solo si seguimos sobre ella. Cuando la propia pantalla pide volver (`history.back()` de un paso, de «‹ Por responder») con la hoja abierta, se salta también esa entrada. Con el
teclado del celular abierto, la hoja se pliega sola. Usar una sugerencia pliega la hoja y deja a la
vista el campo que se llenó: en escritorio (puntero fino) con el foco en él; en pantalla táctil
(`pointer: coarse`) **sin foco** —abriría el teclado sobre el texto elegido y escondería el pie
del paso—: se desplaza el campo al centro y se resalta un instante (`.q-filled-flash`).

**Estados del panel** (ciclo de §6.1, dentro del panel): cargando → `skeleton_card(lines=3)`;
generando una sugerencia nueva → `loading_spinner("sm")` + «Pensando una respuesta…»; sin nada que
sugerir → `empty_state` compacto (§11.8); error → `callout(…, "warn")` con «Reintentar» (el
trabajo de la izquierda sigue siendo válido, por eso `warn` y no `error`).

| Componente | Estado |
|---|---|
| `assistant_panel(*children, title="Qualify te sugiere", open=, on_close=)` | **NUEVO** (`layout.py`, lo renderiza `app_shell(assistant=…)`): columna en escritorio y hoja acoplada en el celular, el mismo árbol, cambia por CSS |
| `assistant_toggle(count=)` | **NUEVO** (`primitives.py`): el botón «Sugerencias» del header |
| `suggestion_card(label, *body, use_label=, on_use=, on_other=)` | **NUEVO** (`primitives.py`): tarjeta con ✦ iris, cuerpo y la fila «Usar… · Otra sugerencia» |
| `AssistantState` (`open`, por sesión, como `NavState.zen`) | **NUEVO** (`Qualify/ui/state.py`) |
| `app_shell(..., assistant=None)` | existente; **cambia**: tercera columna opcional |
| `chat_bubble(direction="out")` | existente: el cuerpo de una respuesta sugerida |
| `skeleton_card`, `loading_spinner`, `empty_state`, `callout` | existentes |

> **Excepción (m-25367364, decisión de Deivid, 2026-12-26):** «Mejorar con IA» de los textos de un Clip no va en este panel: es una tarjeta bajo el campo que mejora (`Qualify/clip_text_ai_view.py`).
> La misma tarjeta va en el editor de Clip bajo el guion del avatar y bajo «Texto en pantalla»
> (`text_panel(under_field=…)`). Sin «Guardar»: al elegir se anuncia «Ya está en tu texto». El
> dato que falta se repite antes de «Crear», sin bloquear, como fila del resumen, solo si ningún
> guion ni texto en pantalla del video lo dice (un aviso por dato) y con su salida: «Puedes crear
> tu video así o tocar «Cambiar» para agregarlo.» Contador del editor: «Puedes pedir versiones N
> veces más hoy [para este texto].»

### 11.5 Formularios

- **Una decisión por paso** (`qualify-ux` §4): un formulario de más de ~3 campos o de dominios
  mezclados va en el marco de paso a paso (§4.5). Lo opcional, detrás de «Más opciones».
- Cada campo dentro de una tarjeta, con **etiqueta visible encima** (size 2, 500), **ayuda con un
  ejemplo debajo** (size 1, `TEXT_MUTED`: «Por ejemplo: 2x1 en shawarmas los martes») y el error
  debajo de la ayuda, en `tomato-11`, con icono y palabra (P1). Placeholder = ejemplo, nunca
  etiqueta (§5.6).
- **Tamaño del texto dentro de los campos en el celular:** la regla está en §11.9.
- Valores ya llenos con lo que Qualify sabe (tu marca, el último producto, el último horario).
- Material: el pozo hundido `lq-field` de siempre (§5.6). Nada cambia en el skin.

| Componente | Estado |
|---|---|
| `form_field(label, control, help=, error=)` | **NUEVO** (`primitives.py`): la receta etiqueta · control · ayuda · error que hoy cada pantalla repite con `rx.text` sueltos; pone `id`/`aria-describedby` |
| `step_frame`, `step_head`, `step_foot` | existentes (§4.5) |
| `more_options(*children)` | **NUEVO** (`primitives.py`): el plegable «Más opciones» que hoy arma cada asistente con `rx.accordion` a mano |

### 11.6 Botones

- Los de §5.5, sin cambios de skin. **Una `solid` por pantalla, y vive en el trabajo** (header,
  tarjeta principal o pie del paso), nunca en el panel de sugerencias ni en el menú.
- En el panel: «Usar …» `soft` (acento), «Otra sugerencia» `ghost`. En el celular, a lo ancho de
  la tarjeta, ≥ 44 px.
- Verbos que dicen quién actúa (N13): «Usar esta respuesta» (la pone en tu cuadro), «Enviar» (lo
  haces tú). Nunca «Responder por mí», «Publicar automáticamente».

| Componente | Estado |
|---|---|
| `rx.button` con el skin del kit | existente; sin primitiva nueva (§10.4) |

### 11.7 Estados vacíos

- `empty_state` de siempre (§7.4): título = el hecho, cuerpo ≤ 2 frases, y **el** botón `solid`
  que lo resuelve (`soft` solo si la cabecera ya tiene el `solid`, §12.5). Vive en una tarjeta del área de trabajo, no suelto (`card=True`).
- **En el panel de sugerencias**, versión compacta (icono `ICON_MD`, título size 3, sin botón
  `solid`): «Elige una conversación y aquí verás una respuesta sugerida.» Nunca un panel en blanco.

| Componente | Estado |
|---|---|
| `empty_state(..., compact=False, card=False)` | existente; `compact` para el panel, `card` para el aviso suelto |

### 11.8 Color

- **Ningún color nuevo** (P10, `rxconfig.py`). Teal = acción principal y lugar activo; slate =
  todo lo neutro; grass/amber/tomato/blue = estados (P1).
- **Iris = lo que propone la IA** (`T.AI_SCALE`, §3.1): la etiqueta ✦ de cada sugerencia, el
  icono del botón «Sugerencias» y el lavado de la cabecera del panel. Siempre con ✦ **y** palabra.
  Es el mismo iris de la zona «Publica»; se distinguen porque la zona no lleva ✦.
- Lo sobrio es la **cantidad**: en el área de trabajo el color va en la acción principal, los
  estados y las identidades de canal; los títulos, las tarjetas y el menú son grises.

### 11.9 Tipografía

- IBM Plex Sans y Mono (§10.11). La sobriedad sale de **menos tamaños**, no de otra fuente:
  - h1 de página: size 6 (24 px) en escritorio, size 5 (20 px) en el celular.
  - h2 de sección: size 4. Título de tarjeta: size 3, peso 600.
  - Cuerpo: size 2 (14 px) en escritorio; **size 3 (16 px) en el celular** para lo que el dueño
    lee de corrido (mensajes, sugerencias, textos de la publicación).
  - Ayuda y meta: size 1, `TEXT_MUTED`.
- Sin mayúsculas fuera de las cabeceras de tabla (§3.2). Sentence case siempre (§7.1).
- **Todo campo de texto mide 16 px en el celular y en pantallas táctiles** (`max-width: 767px` o
  `pointer: coarse`), con una sola regla compartida en `assets/qualify.css`. Con menos, el iPhone
  agranda la página al tocar el campo y la deja agrandada. No pongas un tamaño menor y nunca
  desactives el zoom con los dedos.

| Componente | Estado |
|---|---|
| `page_header` | existente: h1 size 5 en ≤ 640 px (m-25418612) |
| `--q-text-read` (CSS) | **NUEVO token**: 14 px escritorio / 16 px celular, lo leen `chat_bubble`, `suggestion_card` y los campos |

### 11.10 Espaciado

- Escala Radix de 4 px (§3.3), con tres usos fijos:
  - **dentro de una tarjeta:** `spacing="3"` (12 px), relleno 1.25 rem (1 rem en el celular);
  - **entre tarjetas:** `spacing="4"` (16 px);
  - **entre secciones:** `spacing="6"` (32 px), con el `h2` pegado a lo suyo.
- Gutter `T.PAGE_X` y aire entre columnas `T.GAP`, sin cambios. El panel de sugerencias usa los
  mismos rellenos que una tarjeta.

### 11.11 Cómo sigue siendo vidrio (resumen)

| Pieza | Material | `backdrop-filter` |
|---|---|---|
| Menú (isla única propuesta) | *island* (§3.4) | 1 |
| `page_header` sticky | *island* | 1 |
| Panel de página (trabajo) | opaco | 0 |
| Tarjetas del trabajo y del panel | *card* (relieve, sin blur) | 0 |
| Panel de sugerencias (columna u hoja) | opaco con cabecera de lavado iris y borde `--q-glass-edge` | 0 |
| Barra inferior / pie del paso | opaco (§4.4, §4.5) | 0 |
| Popover, diálogo, `drawer`, toast | *island* | +1 mientras está abierto |
| **Total** con un overlay abierto | | **3** (hoy 8) |

### 11.12 Lo que la historia 2 (m-25249765) tiene que cambiar

- **Tokens / CSS** (`assets/qualify.css`, bloque del shell): `--q-assist-w` (360 px),
  `--q-assist-peek-h` (52 px), `--q-assist-sheet-max` (45dvh), `--q-text-read`; expuestos en
  `Qualify/ui/tokens.py` como `T.ASSIST_W`, `T.ASSIST_PEEK_H`, `T.TEXT_READ`. La reserva inferior
  del panel de página suma la franja de la hoja a `--q-bottom-bar-h`.
- **Componentes existentes que cambian:** `app_shell` (slot `assistant`, contracción automática
  del menú entre 900 y 1279 px), `sidebar` + `glass-nav.js` (isla única, si se aprueba),
  `page_header` (h1 size 5 en el celular; sitio para `assistant_toggle`), `page_body` (ancho de
  lectura: no se construyó aquí; llegó con CONS-12, §12.8), `empty_state` (`compact`).
- **Componentes NUEVOS:** `assistant_panel`, `assistant_toggle`, `suggestion_card`,
  `AssistantState`, `card_grid`, `form_field`, `more_options`.
- `/design` muestra cada uno; `test_design_system_guard.py` gana una regla: ninguna página arma a
  mano su panel de sugerencias ni su etiqueta ✦.

### 11.12-b Lo que construyó la historia 3 (m-25249766)

Decisiones del fundador (2026-12-06): (1) el panel solo reúne la ayuda con IA que ya existe, sin
chat libre ni llamadas nuevas; (2) «Pedir más a Qualify» va en el panel solo cuando se acabaron
las creaciones, como última tarjeta y sin ✦ (`suggestion_card(..., ai=False)`); (3) el menú es
**una sola isla**; (4) en escritorio el panel empieza abierto y se recuerda si el dueño lo cierra.

- **Menú:** `sidebar()` es una isla (`.q-rail-island`); cada grupo es `_nav_group` y las zonas
  «Atiende» y «Publica» son bandas internas con su lavado alfa 3 y línea alfa 6 sobre el color
  del panel al 70 % (una banda casi opaca: en una isla alta la luz del puntero, el brillo y la
  capa de profundidad del vidrio caen sobre las bandas). Superficies con `backdrop-filter` del
  shell, medidas en `/design` a 1440 px: **7 → 2** (menú + encabezado), más la cápsula mientras
  se usa el menú. Filas de 32 px en escritorio (44 px en el cajón del celular) y 8 px entre
  grupos: el menú mide 845 px de contenido; cabe entero en una ventana de 900 px de alto y en
  una de 768 px se desplaza 77 px (cabría solo cambiando el tamaño de letra o la línea «Pronto»).
- **Contraste sobre el vidrio** (WCAG 4.5:1, calculado con los colores de Radix slate/teal/iris y
  el material de §3.4, en el punto más claro del fondo con todas las luces del vidrio sumadas):
  etiquetas del menú fuera de banda (gray-11) ≥ 5,4:1 claro y ≥ 5,2:1 oscuro; texto del
  encabezado (gray-12) ≥ 15:1; filas dentro de una banda: claro gray-11 ≥ 4,8:1, oscuro gray-12
  ≥ 6,1:1 (con gray-11 daba ≈ 1:1 sobre la mancha verde del fondo). Fallaban también el texto
  tenue (gray-10, entonces `TEXT_MUTED`: 2,5–3,8:1) y la etiqueta de zona teal-11 en claro
  (≈ 4,1:1): dentro de `.q-sidebar` y `.q-page-header` `--gray-10` vale `--gray-11`, y `zone_ink`
  usa el paso 12. Desde m-25386971 `TEXT_MUTED` es gray-11 en toda la app.
- **El menú, medido en pantalla** (m-25418607, píxeles reales detrás del texto, con el vidrio
  encendido, 1280 y 360 px): todo su texto da ≥ 4,5:1 en claro y oscuro. Lo más justo es la opción
  activa o señalada en oscuro (4,74:1) y las filas en claro (4,83:1). Para llegar ahí, solo en el menú
  (`.q-sidebar` y la etiqueta del menú contraído): sin capa de profundidad; en oscuro, sin luz del puntero ni brillo de esquina y
  una cápsula que oscurece lo que tiene detrás (brillo 0,45) con menos blanco; en claro, una sombra
  de cápsula más corta, que ya no mancha la fila de abajo. «Qualify», en el crédito, va en gris 12. Con la cápsula en otra fila, la
  opción activa conserva un fondo plano `gray-a4`. La etiqueta del menú contraído, visible, no
  lleva `filter`: con él su vidrio no ve la página y el texto daba 2:1.
- **Panel:** `assistant_panel` (lo recibe `app_shell(assistant=…)`), `assistant_toggle` en las
  acciones de `page_header` (fijas a la derecha de la primera fila; el subtítulo se parte),
  `suggestion_card`. Abierto/cerrado vive en `NavState` por sesión (fundador, 2026-12-06,
  decisión B): `assist_closed` se recuerda; `assist_sheet` vuelve a plegada en cada página. La
  regla de higiene del cierre de sesión (`test_no_client_persistence_without_tenant_namespace`)
  no deja guardar nada en el navegador.
- **Anchos (§11.1, fundador 2026-12-06, decisión A):** desde **900 px** el panel es la columna de
  360 px; entre 900 y 1279 px, abierta, contrae el menú a 72 px sin tocar `NavState.zen` (al
  cerrarla vuelve como estaba; el logo del menú contraído, o Ctrl ., cierra el panel, también si
  el dueño ya tenía el menú contraído). En una tableta táctil (sin puntero que pase por encima)
  la columna empieza en 1280 px: entre 900 y 1279 px tendría un menú de iconos sin nombres, así
  que ahí usa la hoja y el menú conserva sus etiquetas. Bajo el dedo (`pointer: coarse`) las filas
  del menú siguen midiendo 44 px. Por debajo de 900 px
  es la hoja acoplada **debajo** del trabajo, en la misma caja: el trabajo se achica y sigue
  desplazándose, nunca queda tapado. Una columna cerrada llega plegada a la hoja.
- **Teclado:** Esc cierra el panel si el foco está dentro; **Alt+S** lo abre y lo cierra (no
  mientras se escribe en un campo; no Ctrl+/, que en un teclado español es Ctrl+Mayús+7;
  `aria-keyshortcuts`, y en Mac la ayuda dice «⌥ S», como la del menú dice «⌘ .» en vez de
  «Ctrl .»); al
  cerrarlo el foco vuelve a «Sugerencias». El menú «Más» del celular lleva el foco a «Cerrar el
  menú» al abrirse y lo devuelve a «Más» (`#q-more`) al cerrarse con ✕.
- **Pantallas:** todavía ninguna pantalla de clientes pasa su ayuda al panel (solo `/design`
  muestra el panel vivo): la ayuda de hoy está metida en el flujo de cada pantalla y moverla es
  trabajo de la historia 4 (m-25249767).
- **Criterios de aceptación de la historia 4 (m-25249767)**, que esta historia no puede probar
  sin una pantalla real: el «atrás» del celular cierra la hoja antes de salir de la página;
  «Usar…» pliega la hoja y lleva el foco al campo que se llenó; y la regla de
  `test_design_system_guard.py` de §11.12 («ninguna página arma a mano su panel de sugerencias
  ni su etiqueta ✦») se escribe cuando las pantallas pasen su ayuda al panel.

### 11.12-c Historia 4: Crear pieza (m-25249767)

Primera pantalla de clientes que pasa su ayuda con IA al panel. Capturas antes y después, a
1440 px y 375 px: [`mockups/rediseno-copilot-glass/capturas/crear-pieza/`](mockups/rediseno-copilot-glass/capturas/crear-pieza/).

- **Lo que pasó al panel** («Qualify te sugiere», `content_generator._create_assistant`):
  - **«Mejorar mi texto»** y sus versiones (m-25017274). Antes vivían debajo del campo «¿Qué
    quieres en…?» como tarjetas de radio; ahora cada versión es un `suggestion_card` con su
    enfoque como etiqueta y «Usar esta versión» («Ya está en tu texto» si es la que está en el
    campo), y debajo «Ver otras versiones». Sin versiones todavía, un `empty_state(compact)`
    con el botón «Mejorar mi texto» (soft). Pensando: `loading_spinner` + «Pensando otras
    formas de decirlo…». Error: `callout(warn)` + «Reintentar». Mismos manejadores de siempre
    (`enhance_context`, `choose_context_version`): ninguna llamada nueva al modelo, no gasta
    creaciones. Solo aparece donde está el campo (paso «Qué decir», o el panel general de
    «Arma tu video»); en los demás pasos del asistente, un vacío compacto que dice qué va a
    aparecer.
  - **Dónde no hay panel:** Galería, Variaciones y Descubrir ideas no tienen ayuda con IA, así
    que no dibujan ni el panel ni el botón «Sugerencias» (§11.4). **Excepción:** con un contador
    en 0 el panel se muestra igual, para «Pedir más a Qualify» (`_assist_shown`). Por eso el
    panel abre por defecto en escritorio solo donde hay algo que sugerir, y si el dueño lo cerró
    (`NavState.assist_closed`) se queda cerrado.
  - **«Pedir más a Qualify»**, solo cuando un contador está en 0 (el del resumen o el de las
    partes), como **última** tarjeta y sin ✦ (`ask_more_card`, `suggestion_card(ai=False)`).
    En el trabajo queda el aviso de por qué «Crear» está apagado y, **solo donde el panel
    es una hoja plegada** (por debajo de la columna; `.q-ask-more-phone`), también el
    `ask_more_block` bajo el aviso del resumen y del motivo de las partes: así el celular no
    queda sin salida (N4). En escritorio, con el panel a la vista, queda solo la tarjeta.
    Configuración conserva su `ask_more_block`.
- **Arranca cerrado donde no hay nada que sugerir (m-25418625):** en un paso sin el campo de texto y sin contadores en 0, la columna empieza cerrada (`idle`); si el dueño la abre, se queda abierta.
- **Lo que se quedó en el trabajo:** «Volver a mi texto» (edita el trabajo, no es una
  sugerencia), el aviso de creaciones del mes y «Usar el video de 15 segundos».
- **Celular, cabeza y pie del paso:** la cabeza del paso es opaca (como el pie) para que el
  contenido que se desplaza no se transparente; y con el teclado abierto, que esconde el pie, se
  anula también la reserva que `.q-work` le dejaba (sin hueco vacío al final).
- **Botón «Sugerencias»:** en la cabeza del paso (`step_head(tools=assistant_toggle())`) y en el
  `page_header` de los modos sin pasos.
- **Criterios de §11.12-b cumplidos:** «Usar…» pliega la hoja y deja a la vista el campo
  (`suggestion_card(fills=<id del campo>)`: foco en escritorio; solo resaltar en táctil, el manejador de la pantalla ya coloca el campo; la tarjeta se bloquea con `disabled`/`loading` mientras el manejador ignoraría el toque); el «atrás» del celular pliega la hoja abierta
  antes de salir (una entrada de historial marcada con la dirección, en `_ASSIST_KEYS`);
  `test_design_system_guard.py` prohíbe a las páginas `rx.el.aside`, las clases `q-assist` /
  `q-suggestion`, el ✦ escrito a mano y `T.AI_SCALE`.
- **Componentes:** `empty_state(compact=True)`, `more_options` (antes `_more_options` de
  `content_generator.py`) y `T.READ_MAX` (45 rem, el ancho de lectura de cada paso, antes
  52 rem); los tres con su muestra en `/design` cuando son visibles.

### 11.12-d Historia 4: Por responder (m-25249767)

Segunda pantalla de clientes que pasa su ayuda con IA al panel. Capturas (solo después, 1440 y
375 px): [`mockups/rediseno-copilot-glass/capturas/por-responder/`](mockups/rediseno-copilot-glass/capturas/por-responder/).

- **El chat no se aprieta (fundador, 2026-12-11).** Con el panel abierto al lado de un chat, la
  revisión de UX midió la columna del chat en 115 px a 1024 px (el campo de respuesta, 14 px) y
  297 px a 1366 px (587 px con el panel cerrado). Regla: **por debajo de 1440 px, con un chat
  abierto y la columna de sugerencias abierta, la lista de chats se esconde** como en el
  celular; el «‹ Por responder» del chat vuelve a ella. Es CSS puro, sin ir al servidor
  (`assets/qualify-inbox.css`: `.q-ground:has(.q-assist[data-open="true"]) .q-wa-chats--open`,
  solo donde el panel es columna: desde 900 px con puntero, desde 1280 px en táctil). Medido
  después, con el panel abierto: a 1024 px el chat mide 491 px y el campo 298 px; a 1366 px,
  673 px y 480 px.
- **Abre por defecto solo con algo que sugerir** (§11.12-c): sin chat abierto la columna empieza
  cerrada (`assistant_panel(idle=…)`, `assistant_toggle(idle=…)`); al abrir un chat de
  Instagram se abre. Lo que el dueño elige gana: si la abrió a mano sigue abierta
  (`NavState.assist_opened`), si la cerró sigue cerrada (`NavState.assist_closed`).

- **Lo que pasó al panel** (`conversations_page.messages_assistant`, lo dibuja `responder_page`
  con `app_shell(assistant=…)` y `assistant_toggle` en el `page_header`):
  - **«Sugerir respuesta»** de los chats de Instagram (E4). Antes era una herramienta del cuadro
    de respuesta y el borrador del modelo **entraba directo al cuadro**. Ahora el botón vive en
    el panel (`empty_state(compact)` «¿No sabes qué responder?» con el botón `soft`) y el
    borrador llega como `suggestion_card` «Respuesta sugerida»: la burbuja con el texto, «Revísala:
    tiene datos que no pudimos confirmar.» (`warn`) cuando el generador no pudo respaldar algo y
    «Por confirmar: …», o «Nada sale hasta que la envíes tú.». **«Usar esta respuesta»**
    (`use_suggestion`, `fills="ig-reply-field"`) la pone en el cuadro —reemplaza lo escrito, como
    hacía antes el botón— y dice «Ya está en tu respuesta» si es la que está. **Sin «Otra
    sugerencia»:** el servicio devuelve el borrador ya pendiente para el mismo mensaje
    (`ConversationDraftService.suggest`), así que traería el mismo texto. Ninguna llamada nueva
    al modelo; nada se envía sin «Enviar».
  - Estados: sin chat abierto, «Elige una conversación» (compacto); abriendo el chat,
    `loading_spinner` + «Abriendo la conversación…» (no salta entre estados); pensando,
    «Pensando una respuesta…»; con el chat sin poder responder, «Por ahora no puedes
    responder» con **la razón que ya da el chat** (cuenta desconectada o sin permiso, o la
    ventana de 24 h); la misma razón reemplaza «Nada sale hasta que la envíes tú.» en la
    tarjeta. Si hay que revisarla y el generador no dijo qué dato falta: «Revísala antes de
    enviarla: puede tener datos de tu negocio que no están confirmados.» El contador de
    «Sugerencias» es el mismo de la franja (`messages_assist_count`). Los rechazos y fallas
    siguen siendo los avisos (toast) del manejador, no un `callout` dentro del panel.
  - **Registro del borrador:** la sugerencia del panel es `ConversationsState.offer`; al usarla
    pasa a `suggestion` (la del cuadro) y «Enviar» la decide `accepted`/`edited` como antes. Si
    el dueño responde sin usarla, se marca `discarded` al enviar (antes, al estar ya en el
    cuadro, quedaba como `edited`): cuenta **cualquier envío que salga bien**, sea texto propio,
    solo un adjunto o con el panel que nunca se abrió. El ❤ y la nota de voz **no** la tocan:
    queda pendiente y vuelve la próxima visita. Una sugerencia pendiente de otra visita vuelve
    al panel, no al cuadro. Una plantilla o «Descartar» sobre el cuadro se llevan también la
    tarjeta, para no «Usar» un borrador ya descartado.
- **Lo que se quedó en el trabajo:** el aviso sobre el cuadro «Sugerencia de IA · revísala…» con
  «Descartar» (aparece solo después de «Usar»: edita el cuadro, como «Volver a mi texto» en
  Crear), Botones, Mensajes guardados, adjuntos, ❤ y «Enviar».
- **Dónde no hay panel:** las pestañas «Quieren comprar», «Comentarios» e «Interesados», y
  «Mensajes» con un chat de WhatsApp abierto (WhatsApp no sugiere respuestas,
  `reply_box_vm.draws(…, TOOL_SUGGEST)`): ni panel ni botón «Sugerencias» (§11.4).
- **Preguntas abiertas para el fundador:**
  1. **Borradores de «Comentarios»** (QUA-22, `inbox_page`): cada comentario trae su respuesta
     ya escrita, con «Aprobar y responder» (envía), «Editar», «Regenerar» y por qué hay que
     revisarla, todo en la tarjeta del comentario. No hay un cuadro que «Usar» llene: la
     sugerencia **es** el trabajo y el botón que envía va con ella. Pasarla al panel separa la
     respuesta de su comentario en una lista de muchos. Se quedó donde está.
  2. **«Quieren comprar»** (`followups_page`): el mensaje propuesto **ya viene escrito** en el
     cuadro de cada tarjeta (se llena solo) y «Otra idea» lo reemplaza; sin borrador, «Sugerir un mensaje» lo
     escribe ahí mismo, en un paso del asistente de la tarjeta. Moverlo cambia ese llenado
     automático por un «Usar…» por tarjeta, en una lista. Se quedó donde está.
  3. **Las etiquetas de intención** (comentarios, «Quieren comprar») clasifican, no se usan en un
     campo: no son sugerencias del panel. Se quedaron.
  4. **Un toque más en el celular:** antes «Sugerir respuesta» era un toque en el cuadro; ahora
     es abrir la franja, pedir y «Usar» (tres). La revisión de UX recomienda que la hoja se
     abra sola cuando llega una sugerencia recién pedida. Sin decidir.
  5. **Chat de WhatsApp abierto:** el panel desaparece al pasar de un chat de Instagram a uno de
     WhatsApp (en escritorio el trabajo se ensancha). La revisión de UX recomienda dejar el
     panel con un vacío que lo explique. Sin decidir.

### 11.12-e Historia 4: Tu semana / Planificador (m-25249767)

Tercera pantalla que pasa al panel. El Planificador **no tiene ayuda con IA**: lo que se le
sugiere al dueño ya lo leía la semana, así que el panel reúne eso y nada más (ninguna llamada
nueva, ninguna creación gastada). Las dos tarjetas van **sin ✦** (`suggestion_card(ai=False)`),
como «Pedir más a Qualify»: no son propuestas de la IA. Capturas (solo después, 1440 y 375 px):
[`mockups/rediseno-copilot-glass/capturas/tu-semana/`](mockups/rediseno-copilot-glass/capturas/tu-semana/).

- **Lo que hay en el panel** (`planner_page.planner_assistant`, con `app_shell(assistant=…)` y
  `assistant_toggle` en el `page_header`):
  - **«Por programar»**: «Tienes N publicaciones aprobadas esperando día y hora.» con
    «Programar mis N publicaciones» (`soft`), que abre el panel de programar con todas ya
    elegidas (`open_assign_waiting`). Nada se programa hasta que el dueño confirma ahí. Sin
    cuentas conectadas el botón se apaga y la tarjeta dice por qué. Una tarjeta, no una por
    publicación: la lista con arrastrar al calendario sigue siendo la tarjeta «Por programar»
    del trabajo.
  - **«Fecha especial»** (m-24976896): el aviso de temporada salió del trabajo (era un
    `callout` arriba de la semana). «Crear para …» lleva a Tu marca con esa fecha elegida;
    «Ahora no» lo descarta para esa temporada (`dismiss_season_notice`), como antes.
  - **Sin nada que sugerir:** `empty_state(compact)` «Nada pendiente por ahora» con «Crear una
    publicación» (`soft`): no es un callejón sin salida, no necesita excepción en
    `test_no_dead_ends.py`.
- **Abre por defecto solo con algo que sugerir** (`idle=PlannerState.assist_idle`, §11.12-c);
  el contador de «Sugerencias» y de la franja es el número de tarjetas
  (`PlannerState.assist_count`).
- **La semana no se aprieta.** Con la columna abierta, la tarjeta «Por programar» que se abría
  sola al lado de la semana (desde 80em) ya no se abre sola: menú + semana + «Por programar» +
  panel dejaban unos 50 px por día a 1440 px, y el panel ya trae esas publicaciones. Si el
  dueño la abre desde la barra, se abre (`_auto_unscheduled_yields`); el botón de la barra dice
  lo que se ve.
- **Lo que se quedó en el trabajo:** la semana vacía con su botón principal (`solid`), la línea
  de «Por programar» del celular, «Publicación del mes» (es un ajuste con costo, no una
  sugerencia), filtros, aprobar, el detalle, subir lo tuyo y la vuelta a la semana.
- **Celular:** la hoja de siempre (§11.4). «Programar mis N…» y «Crear para …» pliegan la hoja
  antes de abrir el panel de programar o de salir.
- **De 1024 a 1279 px:** la tarjeta «Por programar» no se abre sola, porque su columna al lado
  de la semana empieza en 80em (m-25465435); el dueño la abre desde la barra.
- **Cabecera y barra:** «Lista / Calendario» vive ahora en la barra de la semana (junto a
  «Hoy» y «Por programar»; en una ventana angosta baja a su propia línea), no en el
  `page_header`; las acciones de la cabecera pasan a una segunda fila en vez de recortarse.
- **Sin pasar al panel (para el fundador):** el plan de anuncios del mes (`month_plan_card`)
  vive en Anuncios y su lectura no corre en el Planificador; traerlo sumaría una lectura de
  anuncios a cada visita de la semana.

### 11.12-f Historia 4: Galería / Catálogo (m-25249767)

Cuarta pantalla que pasa al panel. Galería **no tiene ayuda con IA**: el panel reúne dos avisos
que la pantalla ya leía (ninguna llamada nueva). Las dos tarjetas van **sin ✦**
(`suggestion_card(ai=False)`): no son propuestas de la IA. Capturas antes y después, a
1440 px y 375 px: [`mockups/rediseno-copilot-glass/capturas/catalogo/`](mockups/rediseno-copilot-glass/capturas/catalogo/).

- **Lo que hay en el panel** (`catalog_page.catalog_assistant`, con `app_shell(assistant=…)` y
  `assistant_toggle` en el `page_header`):
  - **«Fotos que faltan»** (mientras algún producto no tenga foto): «3 productos no tienen foto.
    Súbeles una para poder crear publicaciones con ellos.» (singular y plural en
    `catalog_vm.missing_photo_suggestion_text`). Si hay productos con foto y sin ella, el botón es
    «Ver los 3 sin foto»: filtra la lista y lleva a «Productos»; la tarjeta se queda mientras el
    filtro está puesto, con «Ver todos los productos», para que la columna no se mueva bajo el
    dedo del dueño. Si ninguno tiene foto (o el filtro de problemas de WhatsApp manda), filtrar no
    diría nada: la misma tarjeta sale con «Ir a mis productos» (solo lleva a la lista, sin
    filtrar), para no decir «al día» con fotos pendientes.
  - **«Agrupar tus productos»**: el aviso «Tienes N productos sin categoría…» salió del trabajo (era un
    `callout` arriba de «Productos»); «Agruparlos» abre el mismo flujo de antes.
  - **Sin nada que sugerir:** `empty_state(compact)` «Tu galería está al día» con «Crear una
    publicación» (`soft`).
- **Abre por defecto solo con algo que sugerir** (`idle=CatalogState.assist_idle`, §11.12-c); el
  contador es el número de tarjetas (`CatalogState.assist_count`).
- **Lo que se quedó en el trabajo:** el filtro «Ver todos los productos», que ahora solo aparece
  mientras el filtro está puesto (la lista filtrada siempre tiene su camino de vuelta, aunque el
  panel esté cerrado); el bloque de WhatsApp (`bulk_block`) y el filtro de problemas de WhatsApp
  son configuración con sus propios estados, no una sugerencia sobre los productos; «Ordenar tu
  menú», Pinterest y las fotos y videos del negocio.
- **Orden del trabajo (2026-12-28, m-25418627): los productos primero**, para que en un teléfono
  de 360 px la primera fila se vea al entrar: «Productos», luego las fotos y videos del negocio,
  las imágenes del estilo y Pinterest (solo si se puede usar, o si falló su lectura). Del bloque
  de WhatsApp, **lo que pide atención queda arriba de la cuadrícula** (una actualización en curso,
  su resumen o cambios pendientes con su botón), igual que el permiso perdido; lo demás
  (invitación a pedir el catálogo, «subir tus productos», «todo al día») va debajo. Un error sale junto al
  botón que se tocó y, al empezar una subida, la pantalla lleva al progreso. Se dibuja en
  un solo lugar, nunca en los dos. «Más opciones» (`more_menu(words=True)`,
  en la cabecera de «Productos») reúne «Elegir para una publicación», «Ordenar tu menú», «Ya no
  se ofrecen (N)», «Ir a fotos y videos de tu negocio» e «Ir a tus productos en WhatsApp» (este
  solo cuando el bloque está debajo). Sin
  productos no hay menú y «Elegir para una publicación» va debajo del estado vacío.
- **Sin panel (ni botón):** ordenando, eligiendo para una publicación y con el catálogo vacío
  (§11.4): ahí no hay ayuda que dar.
- **Celular:** la hoja de siempre (§11.4); los botones de las tarjetas la pliegan antes de actuar.
- **Cuadrícula:** `card_grid(min_col="12rem")` y el esqueleto con la misma forma; con el panel
  abierto el trabajo es más angosto y las columnas por ancho de la ventana apretaban las tarjetas.
- «Más detalles» del paso del nombre usa `more_options`.

### 11.12-g Historia 4: Tu marca (m-25249767)

Quinta pantalla que pasa al panel, solo `/brand/kit`: los asistentes de primera vez (`/brand`,
`/brand/connect`, `/brand/manual`) se dibujan igual que antes. Capturas antes y después, a
1440 px y 375 px: [`mockups/rediseno-copilot-glass/capturas/tu-marca/`](mockups/rediseno-copilot-glass/capturas/tu-marca/).

- **Lo que hay en el panel** (`brand_kit_editor.brand_assistant`, con `app_shell(assistant=…)` y
  `assistant_toggle` en el `page_header`, después de «Editar mi marca»; los dos botones miden 44 px):
  - **«Mejora tu marca (opcional)»** mientras falte preparar la voz (`needs_voice`): «Preparar mi
    voz» abre «Voz y tono» y «Ahora no» la oculta en esta visita. Se oculta mientras «Voz y tono»
    está abierta; con otra sección abierta y con cambios, preguntar es lo mismo que en cualquier otro
    camino (ver abajo). El generador manda aquí con `/brand/kit?seccion=voz&volver=/create`. Antes era una fila en el
    trabajo (`_voice_row`). Sin ✦: no es una propuesta de la IA.
  - **«Tu letra»** mientras esa sección esté abierta y haya un logo: «Detectar desde tu logo»
    (con ✦, es la propuesta de la IA).
    Va primero: es lo que el dueño está editando, y en la hoja del celular se ve una tarjeta. No usa `fills`: la lectura es lenta y el nombre llega
    después, con un aviso; enfocar el campo antes no diría nada. La hoja solo se pliega.
    El botón salió de `_typography_editor(with_detect=False)`; los asistentes lo siguen dibujando.
    Con «Tu letra» abierta, una línea apagada lo dice: «¿No sabes cuál es? En las
    sugerencias la buscamos en tu logo.», o sin logo «Sube tu logo y te ayudamos a encontrar tu letra.»
- **Sin tarjeta no hay panel ni botón** (tampoco mientras cargan los datos): sin estado vacío ni
  `idle`. El contador es el número de tarjetas.
- **Lo que se quedó en el trabajo:** el documento de marca («¿Tienes un documento de tu marca?»)
  y «Analizar mi voz» también usan la IA, pero el dueño sube un archivo o graba dentro de la
  sección: son parte de su trabajo, no una sugerencia. También el avatar animado, los stickers y
  videos, los permisos de anuncios y los negocios parecidos (contenido y ajustes con sus propios
  estados), los avisos y el camino de vuelta.
- **Abrir otra sección con cambios sin guardar** (`BrandEditState._open`, la única puerta: «Cambiar»,
  «Editar mi marca», «Preparar mi voz», «Subir mi logo»): pregunta «¿Abrir otra sección sin
  guardar?» (`ui.unsaved_dialog`, el mismo de Galería): «Seguir editando», «Descartar cambios» y
  «Guardar y seguir», que guarda la sección abierta y luego abre la pedida. Dice «Tienes cambios sin
  guardar en «Marca».» y, mientras se lee un audio o un documento, que hay que esperar. Si no se puede
  guardar, se queda en su sección (se baja hasta ella) con el aviso «No pudimos guardar «Marca». Tus
  cambios siguen aquí.»; «Seguir editando» también vuelve a ella. Sin cambios no pregunta. Con un
  guardado en curso no pregunta ni descarta: el toque espera y la sección se abre al terminar;
  «Cancelar» no hace nada hasta entonces. Lo que se escribe mientras se guarda no se guarda: la
  sección sigue abierta y, si había un toque esperando, pregunta como cualquier otro. La página espera
  también a que se lean los archivos del logo (`BrandWizardState.assets_loaded`) para no tomar una
  foto vacía de la sección.
- **Celular:** la hoja de siempre (§11.4); los botones de las tarjetas la pliegan antes de actuar.
  La barra y la hoja siguen apartadas mientras el foco esté dentro de la sección abierta
  (`.q-kit-section--open:focus-within`): si volvían al soltar el campo, se quedaban con el toque
  de «Cancelar» o «Guardar».

### 11.12-h Historia 4: Revisar publicación (m-25249767)

Sexta pantalla que pasa al panel, solo `/drafts/<id>` (`creative_pages.draft_assistant`, con
`app_shell(assistant=…)` y `assistant_toggle` en el `page_header`). Capturas antes y después, a
1440 px y 375 px: [`mockups/rediseno-copilot-glass/capturas/revisar-publicacion/`](mockups/rediseno-copilot-glass/capturas/revisar-publicacion/).

- **Lo que se mudó:** «Sugeridas para tu texto» (antes «Sugerir con IA», bajo el campo de etiquetas)
  es ahora la tarjeta **«Etiquetas para tu texto»** (con ✦). Mismos controladores
  (`suggest_hashtags_ai`, `add_all_ai_hashtags`): ninguna llamada nueva al modelo.
  - Sin ideas: una línea de lo que se obtiene y «Sugerir etiquetas». **No pliega la hoja del
    celular**: las ideas llegan a la hoja.
  - Buscando: `loading_spinner` y «Buscando etiquetas para tu texto…», sin botones (no hay doble toque).
  - Con ideas: los tres grupos (cada etiqueta se agrega con un toque; la «i» abre el motivo), la
    cuenta («3 de 5 recomendadas», para ver el resultado de un toque con el trabajo tapado),
    «Agregar las N mejores» (solo si queda alguna; pliega la hoja y enfoca el campo de etiquetas,
    `fills`, y lleva el campo «Etiquetas» a la vista bajo el encabezado, sin animación si el dueño pidió menos movimiento) y «Sugerir otra vez» (siempre). Si ya se agregaron todas: «Ya agregaste todas las sugeridas.» La explicación es una línea: «Las marcadas «Mejor» son las que más te sirven.»
    El aviso (`ai_hashtags_note`: error, sin texto, nada nuevo) sale en todo estado menos buscando.
- **Lo que se quedó en el trabajo:** «Palabras de tu texto» (`hashtag_suggestions`) sale de las
  palabras del propio texto, sin IA (nunca ofrece una ya elegida), y sigue visible aunque haya ideas: es parte de escribir las etiquetas. Debajo, una línea apagada:
  «¿No sabes cuáles poner? Te las proponemos en «Qualify te sugiere».» «Pedir otra versión» es una
  decisión del dueño sobre la publicación, no una ayuda.
- **Sin panel ni botón:** fuera de la edición (solo se ve la publicación), mientras carga o se hace la publicación, si falló sin versiones que revisar, en una
  pieza propia (`is_own_media`, nunca se edita) y en el video por partes (su vista es otra). El
  contador es el número de tarjetas: 1.
- **Respuesta tardía:** si el dueño cancela, cambia de versión o abre otra publicación mientras se
  buscan las etiquetas, la respuesta se descarta (`_ai_hashtags_call`, que `_fill_edit_fields`
  mueve) y el botón queda libre; abrir la publicación de nuevo también cura un aviso de «buscando»
  que dejó un reinicio del servidor.
- **El orden es el de la decisión** (CONS-18, m-25418622): los avisos que hay que leer primero,
  la publicación (lo que se ve y su texto), cómo se ve el video (hoja de contactos y «Recortar
  partes»), la decisión, la campaña y después las marcas y la tarjeta de TikTok. La tarjeta de la
  decisión dice qué pasa al aprobar, sin botones.
- **«Aprobar» siempre a la vista:** «Aprobar», «Pedir otra versión» y «Descartar» van en el pie de
  decisión (§4.5). Solo está mientras hay algo que decidir y **no se está editando** (texto,
  «Recortar partes», «Rehacer esta parte»), ni mientras carga, se hace o falló la pieza, ni en el
  video por partes. **Nunca hay dos barras fijas abajo: gana la de edición.** Si «Aprobar» está
  apagado, el motivo se lee en el pie cuando un dato conocido lo explica. Con el formulario de las
  palabras de la imagen abierto, en el celular el pie se aparta (`.q-rv-editbar`).
- **Palabras:** «Primera frase» (no «Gancho»), «Versión N» para las versiones guardadas y
  «Texto N» para las opciones de texto.
- **Columnas por el espacio del trabajo** (`.q-rv-review`, consulta de contenedor, no el ancho de la ventana: el panel le quita 360 px): una columna bajo 42 rem; medios 20 rem + 2 rem de separación desde 42 rem y 24 rem + 2,5 rem desde 60 rem. En el celular «Cancelar» y «Guardar cambios» comparten fila (44 px de alto, sin íconos bajo 480 px).
- **Celular:** la hoja de siempre (§11.4); el botón principal la pliega, «Sugerir etiquetas» no.
  La barra de «Cancelar» y «Guardar cambios» queda encima del menú de abajo (antes la tapaba), y el
  menú de abajo sigue apartado mientras la barra esté en pantalla (`.q-rv-editbar`, clase solo de esta barra: la de Variaciones no la tiene).
  La hoja no: solo existe al editar y en ella está «Sugerir etiquetas»; la pliega únicamente un campo de texto enfocado (el teclado).
  Para que el clic no se pierda (m-25383981), pulsar un botón de esa barra no mueve el foco (`_KEEP_BAR_STILL`, con ratón o con el dedo):
  nada cambia de sitio bajo el puntero, y el campo suelta el foco al hacer clic, antes de guardar. En Tu marca el mismo guion lo hace
  solo al tocar y sin un campo enfocado: el menú no se esconde bajo el dedo.

### 11.12-i Historia 4: Promocionar una publicación (m-25249767)

`/drafts/<id>/promote` ya usa el marco de paso a paso, las tarjetas y los campos del estilo nuevo.

- **Sin panel ni botón «Sugerencias».** La «Sugerencia» de monto (`promotion_page._suggestion`) se
  queda encima del campo: sale de una tabla y de reglas, no de la IA (`BudgetSuggestion`), y en el
  celular la hoja empieza plegada: el dueño no la vería justo cuando escribe cuánto invertir.
- **«Usar $140.000 COP»** sigue la regla de §11.4: en pantalla táctil el campo se resalta sin
  foco (`focus_field_script`). Con el foco, el teclado se abría y desaparecían «Atrás» y «Revisar
  resumen».
- **Casillas:** la caja queda a la altura de su texto (clase `q-check-tall`,
  para las casillas con `min_height` de 44 px).

### 11.12-j Historia 4: Inicio (m-25249767)

`/` ya usa las tarjetas, los botones y el estado vacío del estilo nuevo.

- **Sin panel ni botón «Sugerencias».** Todo lo que hay son conteos y reglas fijas, sin IA.
- **Las tarjetas de una fila miden lo mismo:** `_card_link` pasa `height="100%"` al enlace y a la
  tarjeta, así que una etiqueta de dos líneas no desiguala la fila.
- **Un botón por acción:** la semana tranquila cede «Crear publicación» cuando «Todo al día» ya lo
  ofrece (`~HomeState.all_clear`), y «Conecta tu Instagram para ver esto» va sin botón porque el
  paso pendiente de arriba ya lleva a «Tus redes».
- **Un enlace que parece botón es un solo elemento:** `button_link` (`ui/primitives.py`) =
  `rx.button(<enlace de react-router>, as_child=True)`: una sola parada de teclado, HTML válido y
  sin el color ni el subrayado de `rx.link` sobre el botón, sea cual sea su variante.
- **Los títulos de `empty_state` van centrados** en todas las pantallas, también si ocupan dos
  líneas en el celular.

### 11.12-k Historia 4: Por aprobar (m-25249767)

`/drafts` ya usa los botones, las tarjetas y los estados del estilo nuevo.

- **Sin panel ni botón «Sugerencias».** La lista no tiene ayuda de IA.
- **Cada cosa se dice una vez** (CONS-22, m-25418624): el total solo va en la pestaña («Publicaciones (4)»; la línea «2 de 5 publicaciones» y «Quitar filtros», solo con un filtro: la línea, si deja publicaciones por fuera), «Todas» no lleva número, los filtros de estado salen solo con dos estados o más (o si se usó uno en esa visita) y la tarjeta no dice «La publicación no está aprobada.».
- **Si la carga falla, lo dice** con «Reintentar» (`load_error`, el mismo aviso de «Aprobados»):
  nunca «¡Al día!» encima de un error. Si falla una recarga, las tarjetas siguen a la vista.
- **Los filtros solo aparecen si hay algo por aprobar** (`pending_count > 0`); «Nada con esos
  filtros» también. Su «Crear publicación» es `soft` y no sale en el celular: la barra de abajo
  ya tiene «Crear». Aquí decía que «Revisar», que se repite en cada tarjeta, es la `solid`: lo
  reemplaza la decisión del 2026-12-27 (§10.20-3): el botón principal de cada tarjeta es `soft` en
  el color de acento; debajo van las secundarias en gris y «Descartar» de último (§6.2).
- **«Aprobar los listos (n)»** va junto al avance de la temporada, antes de las tarjetas.
- **`button_link` es la pieza de la casa** para un enlace que parece botón: desde CONS-7
  (m-25418610) ninguna pantalla envuelve un botón en un enlace y el tope de esa deuda es 0. Si abre
  otra pestaña: `rx.button(rx.el.a(..., target="_blank", rel="noopener noreferrer"), as_child=True)`.
- **Las etiquetas de la tarjeta conservan su ancho** (no se estiran por la columna), y el
  resplandor «caliente/frío» solo sale junto a su palabra («Por probar» / «Ya probada»).

### 11.12-l Historia 4: Aprobados (m-25249767)

- Sin panel ni botón «Sugerencias»: esta pantalla no tiene ayuda de IA.
- El total solo va en la pestaña: la línea «2 de 5 publicaciones» sale solo si un filtro deja publicaciones por fuera, y el aviso de por qué no puede salir una publicación se muestra siempre (CONS-22, m-25418624).
- Si falla una recarga, las tarjetas que ya estaban siguen a la vista; arriba dice «No pudimos actualizar
  la lista» con «Reintentar» (también en «Por aprobar»).
- En «Stickers y videos», cómo mandarlos va antes de las temporadas.
- «Por probar» / «Ya probada» va abajo a la derecha de la foto y el estado arriba a la izquierda, para que no choquen.
  Un icono cada una (`planner_vm.TEMPERATURE_ICONS`): `badge-check` para «Ya probada» y
  `flask-conical` para «Por probar»; `sparkles` queda para la IA. La ayuda dice cuántas veces salió
  y lo mismo en todas partes (`planner_vm.history_help`): «Todavía no ha salido en tus redes: aún no
  sabemos si funciona.», «Salió 1 vez en tus redes: aún no sabemos si funciona.» o «Ya salió {n}
  veces en tus redes: puedes repetirla.». La leyenda del Planificador: «Ha salido una vez o ninguna:
  aún no sabemos si funciona.» y «Ya salió varias veces: puedes repetirla.». Nada afirma que funcionó.
- No se repite lo que la pantalla ya dice: sin «Aprobado» en los stickers y sin «En calendario» junto a «Programada».
- Los enlaces que parecen botón usan `button_link` con altura táctil de 44 px.

### 11.12-m Historia 4: Resultados (m-25249767)

- Sin panel ni botón «Sugerencias»: esta pantalla no tiene ayuda de IA.
- Un error nunca deja ceros a la vista: si falla una carga, las cifras no se dibujan y siempre hay un «Reintentar»
  (o «Iniciar sesión» si la sesión se cerró), con `retry_callout`. Si en WhatsApp fallan las dos cargas, hay un solo aviso y su botón reintenta ambas.
- Sin ninguna cuenta de Instagram, «Quién habla de ti» solo invita a conectarla: sin cifras, filtros ni «Actualizar». Si la
  cuenta solo necesita reconectarse, la pestaña conserva sus menciones.
- Los miles llevan punto en todas las cifras («1.171»), en Resultados y en Inicio.
  «Reintentar» conserva los filtros que el cliente eligió.
- Los enlaces que parecen botón usan `button_link` con altura táctil de 44 px.
- El selector de periodo de WhatsApp mide 44 px en el teléfono y las seis cifras usan el tono de acento.

### 11.12-n Historia 4: Tus redes (m-25249767)

- Sin panel ni botón «Sugerencias»: esta pantalla no tiene ayuda de IA.
- Una carga fallida siempre ofrece «Reintentar» (o «Iniciar sesión» si la sesión se cerró), con `retry_callout`, y nunca se muestra como «Sin conectar»: Instagram, TikTok y Pinterest.
- Toda desconexión pide confirmación antes de actuar, también la de Pinterest.
- Los textos largos de un botón bajan de línea y no se salen de la tarjeta, ni en un teléfono de 375 px.
- `spacing` en lugar de `gap` sin unidad, que es CSS inválido.
- Los enlaces que parecen botón usan `button_link` con altura táctil de 44 px.

### 11.12-o Historia 4: WhatsApp (m-25249767)

- La ayuda de IA («Escribirlo por mí», «Mejorar mi texto») va junto al texto que escribe: sin panel «Qualify te sugiere».
- El error de leer tiene su propio mensaje, donde iría el contenido y con «Reintentar» al lado (`retry_callout`); lo ya leído se queda y los avisos de acciones siguen arriba.
- No poder leer no es lo mismo que no tener: si falla la lectura de las formas de pago, no se muestra el estado vacío ni «Agregar».
- Con la lista vacía hay un solo botón sólido, el de la cabecera, y por eso el del estado vacío es `soft`. Es la **excepción** de §12.5, no la regla: sin un botón sólido en la cabecera, el del estado vacío es el sólido.
- Un solo botón sólido a la vez (m-25434924). En los 4 pasos del menú es el del pie («Siguiente» o «Publicar en mi WhatsApp»); lo que sale dentro del paso («Publicar», «Agruparlos», «Quedarme con lo mío») es `soft`. En «Más opciones (avanzado)», sin pie, es «Publicar en mi WhatsApp». En el perfil es «Guardar», y en una ventana con pie, el del pie.
- Recién publicado el menú, el sólido es el siguiente paso («Crear mi código QR», o reanudar si está en pausa), también en el paso 4, donde el pie pasa a `soft` hasta que se vuelve a editar.
- Si otro dispositivo guardó primero, «Publicar» queda apagado (gris, no cuenta como sólido) y el sólido es «Quedarme con lo mío», en el paso 4 y en «Más opciones». En los pasos 1 a 3 «Siguiente» sigue prendido y «Quedarme con lo mío» es `soft`.
- En «Interesados», «Crear publicación» de «Quién te espera» es `soft` solo mientras se ve «Copiar enlace» (lista vacía y con formulario); en los demás casos es el sólido. Las tarjetas de la lista no tienen botón sólido, y «Marcar como pendiente» es `ghost` gris.
- «Iniciar sesión» de `retry_callout` es `soft`, como «Reintentar» (§12.5.1): puede salir junto a contenido que conserva su botón sólido.
- Todo botón, selector y campo mide 44 px, y los textos largos de un botón bajan de línea en el teléfono de 375 px.
- `TEXT_FAINT` es solo para lo decorativo; el texto que se lee usa `TEXT_MUTED`.

### 11.12-p Historia 4: Configuración (m-25249767)

- Cada lectura tiene su propio error y su «Reintentar» (`retry_callout`): el aviso por correo, el país y la moneda, el plan y la página web; fallar al guardar usa otro mensaje, no oculta lo ya leído y, si la sesión terminó, ofrece «Iniciar sesión».
- Lo que no se pudo leer no se dibuja con su valor de arranque: el interruptor del correo y el formulario de país y moneda salen solo cuando se leyeron; mientras tanto, un esqueleto de la misma altura.
- `/settings#tu-pagina-web` lleva a la sección completa (título incluido, con `SCROLL_MARGIN_TOP`): la tarjeta se monta después del salto del navegador, así que al terminar de leer se hace el desplazamiento.
- Un solo botón sólido: «Guardar país y moneda» (m-25434924). «Cambiar contraseña», «Pedir más a Qualify», «Ver tu página web» y «Escribir al equipo» son `soft`.
- «Sí» y «No» marcan `aria-pressed`; los botones con texto largo bajan de línea en 320 px; al pedirle al equipo solo queda el aviso verde.
- Los valores de `kv` parten línea en vez de salirse; con `stack=True` la etiqueta va arriba del valor en el teléfono. Los campos de contraseña llevan etiqueta visible.

### 11.12-q Historia 4: Promociones (m-25249767)

Solo `/promotions` (la lista de Anuncios) y `/promotions/<id>` (estado y resultados de un anuncio). Capturas antes y después, a 1440 px y 375 px: [`mockups/rediseno-copilot-glass/capturas/promociones/`](mockups/rediseno-copilot-glass/capturas/promociones/). «Formularios» y «¿Cuánto te conviene pagar por un cliente?» están en §11.12-r.

- Sin panel ni botón «Sugerencias»: el semáforo «Qué te recomendamos» ya va dentro del detalle del anuncio.
- Lo primero de la lista son los anuncios, en `card_grid`; debajo, el plan del mes y, lado a lado, «¿Cuánto te conviene pagar por un cliente?» y «Formularios para clientes interesados», cada uno con su botón `soft`.
- Cada lectura fallida tiene su propio aviso con «Reintentar» (o «Iniciar sesión» si la sesión se cerró), con `retry_callout`: la lista de anuncios, un anuncio, el plan del mes y la tarjeta de cuánto pagar por cliente. Nunca se muestra como «Todavía no tienes anuncios», como «sin plan» ni como «Calcularlo» si ya lo habías respondido.
- Una dirección que no nombra un anuncio de este negocio (mal escrita o de otro negocio) no ofrece «Reintentar» (no serviría): dice «No encontramos este anuncio» y lleva a Anuncios. El servicio lo avisa con `PromotionNotFound`; los fallos pasajeros siguen con «Reintentar».
- Si la sesión se cerró, en la lista queda un solo «Iniciar sesión»: el plan del mes y las tarjetas de abajo no se dibujan.
- Lo que no se pudo comprobar con Meta no se llama «comprobado»: con el estado guardado, el detalle dice «Presupuesto total guardado» y «Final guardado», y «Actualizar con Meta» va justo debajo del aviso ámbar, a la vista en el teléfono. Sin lectura, la etiqueta dice «Estado sin comprobar».
- Los errores de una acción (actualizar, pausar, cambiar) van arriba del anuncio ya leído, sin ocultarlo.
- Un solo botón sólido por pantalla: «Actualizar con Meta» (o «Cambiar imagen o texto» si Meta lo rechazó); el aumento que recomienda el semáforo, «Activar avisos» y las demás salidas son `soft`.
- Ningún enlace envuelve un botón: los enlaces que parecen botón usan `button_link` con altura táctil de 44 px, y los textos largos de un botón bajan de línea en el teléfono de 375 px.

### 11.12-r Historia 4: Formularios y cuánto pagar por cliente (m-25249767)

`/promotions/forms` («Formularios para clientes interesados») y `/promotions/perfil` («¿Cuánto te conviene pagar por un cliente?»). Capturas `antes|despues-{computador,celular}-{formularios,perfil}.png` en [`mockups/rediseno-copilot-glass/capturas/promociones/`](mockups/rediseno-copilot-glass/capturas/promociones/).

- Sin panel ni botón «Sugerencias»: estas pantallas no tienen ayuda de IA.
- Leer y guardar tienen errores distintos (`load_error` y `error`). Si falla la lectura, la pantalla muestra solo su aviso con «Reintentar» (o un único «Iniciar sesión» si la sesión se cerró), con `retry_callout`.
- Formularios: una lectura fallida nunca se dibuja como «Todavía no tienes formularios» ni como «necesitas una página conectada». Sin formularios todavía, el estado vacío lleva el único botón: «Preparar formulario» o, sin página que permita formularios, «Para preparar uno necesitas tu página de Facebook conectada.» con «Revisar Tus redes»; nunca se muestra «Preparar formulario» apagado. Con formularios y sin página, el aviso y «Revisar Tus redes» van arriba de la lista.
- Cuánto pagar por cliente: si falla la lectura, no aparecen las cinco preguntas como si nunca las hubieras respondido, ni la oferta antes del primer anuncio, ni un resultado viejo como si fuera el actual. Si la lectura falla con las preguntas abiertas, el aviso con «Reintentar» va arriba del paso. Si se cerró la sesión, el botón del pie del paso se oculta y solo queda «Iniciar sesión». En la oferta antes del primer anuncio, una lectura fallida nunca bloquea: junto a «Reintentar» está «Seguir con tu anuncio» (`soft`).
- Sin sesión, «Iniciar sesión» aparece de inmediato, sin esqueleto de carga antes.
- Un solo botón sólido por pantalla: «Preparar formulario» o «Continuar borrador» en la lista, el del pie en cada paso, «Promocionar una publicación» (o «Seguir con tu anuncio») en el resultado. «Recibir sus datos aquí», «Preparar otro formulario», «Ahora no, seguir con el anuncio» y «Ver clientes interesados» son `soft`.
- Ningún enlace envuelve un botón (`button_link`, 44 px); «‹ Anuncios» es un `back_link` (§12.2) en la cabecera. Los botones de una tarjeta bajan de línea en el teléfono de 375 px.

### 11.12-s Historia 4: Referentes, Menciones, Clientes interesados y Señales (m-25249767)

`/creadores` (la lista de Creadores), `/creadores/<id>` (lo que sabemos de un creador), `/creadores/comparar` y `/signals` («Oportunidades»). Capturas `antes|despues-{computador,celular}-{creadores,ficha,senales}.png` en [`mockups/rediseno-copilot-glass/capturas/escuchar/`](mockups/rediseno-copilot-glass/capturas/escuchar/). `/menciones` y `/leads` ya no son pantallas: solo redirigen a la pestaña de Resultados (§11.12-m) y a la de Por responder, así que no cambian aquí. Comparar no tiene capturas: hace falta tener dos creadores ya revisados, y revisar uno es una consulta paga.

- Sin panel ni botón «Sugerencias»: estas pantallas no tienen ayuda de IA.
- Si falla la lectura de la lista, la ficha o la comparación, la pantalla muestra su aviso con «Reintentar» (o un único «Iniciar sesión» si la sesión se cerró), con `retry_callout`; nunca «Todavía no revisaste a ningún creador» ni una tabla vacía. Si falla la consulta de la sesión o del negocio antes de leer, también es un error con «Reintentar», nunca un esqueleto de carga que no termina.
- Una dirección equivocada o de otro negocio (`/creadores/<id>`) muestra «No encontramos a este creador» con «Ver tus creadores», nunca «Reintentar».
- Con la lista en error, el encabezado no ofrece «Revisar un creador» ni «Comparar creadores».
- Un solo botón sólido por pantalla: «Revisar un creador» en la lista (o en su estado vacío); en la ficha, «Compararlo con otro creador» o «Revisar otro creador» al pie, que pasa a `soft` en un creador sin revisar porque ahí el sólido es «Revisar ahora»; en Comparar, «Agregar otro a la comparación». «Actualizar» aparece una sola vez: dentro del aviso de datos viejos cuando lo hay; si no, en el encabezado.
- Las tarjetas de la lista usan `card_grid`. Ningún enlace envuelve un botón (`button_link`, 44 px), tampoco la ✕ que quita un creador de la comparación ni «Ir a Por responder» en Oportunidades. «Pronto» es el mismo estado vacío en las tres pantallas de Creadores.

### 11.12-t Historia 4: Promociones por WhatsApp, ajustes de chats y actividad (m-25249767)

`/chats/ajustes` (y `/chats/ajustes/instagram`, la misma pantalla con las preguntas iniciales de una cuenta abiertas), `/chats/ajustes/formas-de-pago`, `/chats/ajustes/whatsapp`, `/chats/ajustes/whatsapp/perfil`, `/chats/ajustes/whatsapp/codigos-qr`, `/chats/ajustes/whatsapp/cuando-estas-cerrado`, `/whatsapp/promociones` y `/connections/whatsapp/actividad`. Las páginas del número comparten el marco y los paneles de WhatsApp (§11.12-o), que ya estaban en el estilo nuevo; aquí se cierra lo que faltaba. Capturas `antes|despues-{computador,celular}-<pantalla>.png` en [`mockups/rediseno-copilot-glass/capturas/ajustes-chats/`](mockups/rediseno-copilot-glass/capturas/ajustes-chats/) (el negocio de prueba local no tiene número de WhatsApp: las páginas del número salen con su invitación a conectarlo).

- Ajustes de chats: los bloques van en `card_grid` (dos columnas en el computador, una en el teléfono). Si falla la lectura, su aviso con «Reintentar» (`retry_callout`) va donde irían las tarjetas de WhatsApp e Instagram; nunca se dibuja como «Todavía no tienes tu número de WhatsApp conectado» ni como «sin Instagram». Si la sesión se cerró, la pantalla muestra solo «Iniciar sesión».
- «Formas de pago» y «Cómo llegar» (que dependen del número) esperan la lectura como una fila de esqueleto: no aparecen ni desaparecen después.
- Sin número o sin cuenta, la salida («Ver cómo conectarlo», «Conectar en Tus redes») es un `button_link` `soft` de 44 px. El único botón sólido de la pantalla es «Activar sonido» cuando hace falta; es un centro de enlaces, sin otra acción principal.
- Páginas del número (menú, perfil, códigos QR, formas de pago, promociones): mientras no se leyeron los números, esqueleto; «Conecta tu WhatsApp para atender y vender desde aquí» solo sale cuando la lectura dijo que no hay número. Cualquier fallo de esa lectura ofrece «Reintentar», nunca un esqueleto que no termina.
- Formas de pago: la lista o la invitación «Cobra por WhatsApp sin dictar tus datos» solo salen cuando se leyeron para el número en pantalla; antes, esqueleto.
- Promociones por WhatsApp sigue pidiendo confirmación antes de enviar (§11.12-o): asistido, nunca automático.
- «Cuando estás cerrado» (m-25460500): el interruptor, los pedidos y el mensaje son un solo borrador con un solo «Guardar» (el único botón sólido). El horario se muestra y se cambia en «Datos de tu negocio», nunca aquí. Sin horario el interruptor no se puede encender y el aviso lleva a agregarlo; si ya estaba encendido, dice que tus clientes no lo están recibiendo. La vista previa es la del servicio, con la hora real de apertura. Con cambios sin guardar, un enlace de la app o cambiar de número pregunta antes (`link_guard`). El «atrás» del teléfono o del navegador no pregunta: lo escrito se guarda por número mientras dure la sesión y aparece al volver, con «Tienes cambios sin guardar.» junto a «Guardar»; si lo guardado cambió mientras tanto, lo dice y ofrece «Ver lo guardado». También sobrevive a recargar la página. «Salir sin guardar», cerrar sesión o cambiar de negocio lo borra.
- `/connections/whatsapp/actividad` no dibuja nada: lleva a «Resultados › WhatsApp» (§11.12-m).
- El interruptor «Responder al primer mensaje» del menú tiene nombre para el lector de pantalla.

### 11.12-u Historia 4: Publicar, Vitrina y Clarity (m-25249767)

`/publish` («Publicar ahora», con `/stories`, que lleva a `/publish?flow=stories`). Capturas `antes|despues-{computador,celular}-publicar.png` (el «antes» del celular es una lectura fallida que no decía nada) y `despues-celular-revisar.png` (sin Instagram, la revisión dice por qué «Publicar» está apagado) en [`mockups/rediseno-copilot-glass/capturas/publicar/`](mockups/rediseno-copilot-glass/capturas/publicar/).

- `/vitrina` y `/clarity` no tienen pantalla: la primera lleva a Inicio (la demo se retiró, m-24848515) y la segunda a Resultados (§11.12-m). No hay nada que pasar al estilo nuevo.
- «Publicar ahora» ya era un asistente por pasos con `app_shell` y `step_frame`, distinto de «Crear pieza» (§11.12-c). Sin panel ni botón «Sugerencias»: «Ideas para tu próxima publicación» sigue en el paso 1, plegada.
- Leer las cuentas tiene su propio error (`load_error`), con «Reintentar» o, si la sesión se cerró, un único «Iniciar sesión» (`retry_callout`). Antes el error solo vivía en el paso «¿En qué Instagram sale?», que no aparece con menos de dos cuentas: una lectura fallida dejaba «Publicar» apagado sin decir por qué. Ahora el aviso sale en el paso 1, en el de la cuenta y en «Revisa y publica».
- Una lectura fallida nunca se dibuja como «Primero conecta tu Instagram» (`no_instagram` exige haber leído), y mientras se lee, la revisión dice «Buscando tus cuentas…» en vez de un resumen vacío.
- Sin Instagram, el paso 1 lo dice en un `callout` de una línea con «Conectar mi Instagram» al lado (en el celular, debajo), para que las fotos sigan a la vista; la cuenta y la revisión usan el estado vacío. Lo elegido y la descripción quedan en la sesión mientras el dueño conecta la cuenta: al volver a `/publish` siguen ahí (vuelve al paso 1; tras la ida y vuelta por Meta, la miniatura puede verse como ícono con el nombre del archivo).
- Un solo botón sólido por estado: «Conectar mi Instagram» es sólido mientras «Siguiente» está apagado (sin archivos) y en la revisión; con archivos elegidos pasa a `soft`, porque una historia se puede abrir en Instagram sin cuenta conectada. Con la sesión cerrada, o con «Te quedaron… sin publicar» en el paso 1 («Continuar»), el pie esconde su botón principal.
- Publicar sigue siendo asistido: nada sale sin que el dueño toque «Publicar» o «Continuar».
- Ningún enlace envuelve un botón: «Conectar mi Instagram» y «Ver mi semana» son `button_link` de 44 px.

### 11.12-v Historia 4: Marca y acceso (m-25249767)

Las pantallas sin menú lateral, que conservan su propio marco: la entrada de la marca (`/brand`, `/brand/connect`, `/brand/connect/setup`, `/brand/manual`; «Tu marca» en `/brand/kit` está en §11.12-g) y el acceso (`/login`, `/forgot`, `/reset`, `/registro` con su alias `/signup`, `/brand/start` «Crea tu marca», `/elegir-negocio` y la página `/404`). Capturas `antes|despues-{computador,celular}-<pantalla>.png` en [`mockups/rediseno-copilot-glass/capturas/marca-acceso/`](mockups/rediseno-copilot-glass/capturas/marca-acceso/).

- **Para ver `/brand/connect` y `/brand/manual` en local:** con el modo estricto de React (el que trae `reflex run`) pueden quedarse en las tarjetas de carga, porque el doble montaje dispara `leave_frame` después de cargar. Arranca con `REFLEX_REACT_STRICT_MODE=false`. En producción React no monta dos veces.
- Sin panel ni botón «Sugerencias»: ninguna de estas pantallas pasa ayuda de IA al panel.
- **El acceso no cambia de comportamiento:** los mismos manejadores de `AuthState`, el campo oculto `next` con la página de vuelta, la invitación y los tres avisos de `/login` (el correo que ya tiene cuenta, el de `login_notice` y «Para abrir esa página, entra a tu cuenta. Al entrar, te llevamos de vuelta.»).
- **Cada campo con su etiqueta visible** (`form_field` con `html_for`, a través de `labeled_field`): «Correo» y «Contraseña» al entrar, «Correo» al recuperar la contraseña, «Nueva contraseña» (con «Mínimo 8 caracteres.») y «Repite la contraseña» al crearla, «Tu correo» en «Crea tu marca». La ayuda queda unida al campo (`aria-describedby`). El autocompletado del navegador sigue igual.
- **Ningún enlace envuelve un botón:** «Crear mi marca», «Volver a iniciar sesión», «Pedir un enlace nuevo» y «Continuar» (negocio agregado) son `button_link` de 44 px; «¿Olvidaste tu contraseña?» y «Crear cuenta en Instagram/TikTok» tienen zona táctil de 44 px.
- **Un solo botón sólido en cada estado:** «Entrar», «Enviarme el enlace», «Guardar y entrar» o «Pedir un enlace nuevo», «Empezar mi marca» o «Seguir», «Quiero que me contacten», «Crear mi cuenta» / «Registrar y entrar», «Ya la creé, continuar». Donde la cara tiene una sola acción, esa es la sólida: «Volver a iniciar sesión» tras pedir el enlace y «Ya tengo mi código» tras dejar los datos (antes eran `soft` y la cara no tenía acción principal).
- **Leer la marca y fallar no es «no tienes marca»:** si no se puede leer lo guardado (`CreativeState.kit_load_failed`, o la entrada de `/brand` en `BrandMinimalState.entry_failed`), la página muestra «No pudimos leer tu marca. Revisa tu conexión y toca «Reintentar»: lo que ya guardaste sigue ahí.» con `retry_callout` en lugar de los pasos vacíos, «Tus redes» como si empezara de cero o «Tu marca está lista». Antes, una lectura fallida abría los pasos vacíos y el guardado de cada paso podía escribir encima de la marca real. «Reintentar» vuelve a cargar la página, así que corre otra vez toda la lectura; la cabeza con «‹ Inicio» sigue arriba y el pie se oculta.
- **«Primero, tu red social» (`/brand/connect/setup`):** no se llama «Crea tu cuenta», porque ese es el registro de Qualify; las dos tarjetas de Instagram y TikTok van directo en la columna de lectura (45 rem, §12.8), sin tarjeta dentro de otra tarjeta; «Atrás» y «Ya la creé, continuar» miden 44 px y el texto largo baja de línea en el teléfono. Textos sin raya ni «vídeo»: «sube tu primer video».
- **`/elegir-negocio`:** conserva el marco de las pantallas de acceso. Si la lista de negocios llega vacía, no se dice «no tienes negocios»: sale «No pudimos leer tus negocios. Revisa tu conexión y toca «Reintentar»: tus negocios siguen ahí.» con `retry_callout` (recarga la página, que decide de nuevo y manda a `/login` si ya no hay acceso en espera). Cada negocio es un botón `soft` de 44 px y «Salir» es `ghost`; los manejadores de `AuthState` no cambian.
- **`/404`:** «Ir al inicio» es un `button_link` de 44 px (antes un botón dentro de un enlace) y, como única acción de la página, es el botón sólido.

### 11.13 Preguntas abiertas para el fundador

1. **Alcance del panel:** ¿solo reúne la ayuda que ya existe (propuesta) o se abre un chat libre
   con la IA (otra historia, con costo por mensaje)?
2. **«Pedir más a Qualify» no es ayuda de la IA:** es un pedido al equipo de más creaciones (con
   enlace de pago). Propuesta: aparece en el panel **solo** cuando se acabaron las creaciones,
   como última tarjeta y sin ✦. ¿O se queda donde está, en Crear y Configuración?
3. **Menú: una isla o seis** (§11.2). La isla única libera 5 superficies con blur y se parece más
   a la referencia; cambia el aspecto del menú.
4. **Panel abierto por defecto en escritorio** en las pantallas con sugerencias, ¿sí o no?
5. **Contraste sobre vidrio claro** (§9.3-5) sigue sin medirse ruta a ruta; esta propuesta no
   pone texto largo sobre vidrio (panel y hoja opacos), pero el menú y el header sí. ¿Se mide en
   la historia 2 o en otra?
6. **Presupuesto de `backdrop-filter`** (§9.3-2): con la isla única baja de 7 a 2 en el shell;
   ¿se mide en un celular de gama media de los clientes (Android) antes de cerrar la historia 2?

---

## 12. Recetas únicas

> **Aprobadas por el fundador el 2026-12-27** (CONS-1, m-25418603). Falta construirlas: cada receta
> dice qué historia la hace, y hasta que esté en `main` la app sigue como antes. Es la excepción a
> «gana el código» de la cabecera: quien toque esa parte sigue la receta. Maqueta:
> [`maquetas/recetas-consistencia.html`](maquetas/recetas-consistencia.html), en claro, oscuro y a 360 px.
>
> Cada receta parte de lo que la app ya hace más veces, no de una idea nueva: mismas primitivas,
> mismos colores, mismo vidrio. Las líneas citadas son de `Qualify/` el 2026-12-27.

**Dos reglas que valen en todas:**

- **Tinta legible.** Donde una receta dice «tinta de acento» (o de un tono), es el paso 12 en claro y
  el 11 en oscuro (§10.20-6). Nunca el paso 9 o 10 como texto.
- **Un relleno por pantalla.** Se cuenta la pantalla completa: cabecera, cuerpo y estado vacío.

### 12.1 Cabecera de página

| | |
|---|---|
| **Pieza** | `page_header(title, subtitle, *actions, badge=, kicker=)` (`ui/layout.py:1019`), que ya usan casi todas las pantallas |
| **Medida** | Título `h1` size 6 (24 px); size 5 (20 px) en el celular (§11.9). Subtítulo size 2 gris 11, una frase. Relleno `T.PAD_HEADER` |
| **Botón** | Una acción principal a la derecha, `solid` size 3, `T.TAP`, icono `ICON_MD`. Como mucho una segunda, `soft`. En el celular bajan a su propia fila, a lo ancho |
| **Orden** | Volver (§12.2) arriba · título con su etiqueta de estado · subtítulo · acciones · cambio de tema |
| **Cuándo** | En toda pantalla del menú y en toda pantalla que se abre desde otra |
| **Cuándo no** | En los pasos de un asistente: ahí va `step_head` (§4.5). La acción de **una** tarjeta no sube a la cabecera |
| **Qué cambia** | Hecho en CONS-10 (m-25418612): un solo tamaño de título (`page_header` ya no lo recibe), size 5 en el celular, el cambio de tema en el mismo sitio en el computador, la acción principal de Tu semana, Galería, Aprobados y Promociones por WhatsApp (la de cada pestaña) en la cabecera a 44 px, y los subtítulos con punto final |

### 12.2 Volver

| | |
|---|---|
| **Pieza** | `back_link` (`Qualify/ui/primitives.py`): `href` o `on_click`, uno de los dos; un solo elemento (`button_link` o `rx.button`), no un enlace con un botón adentro. Mide `T.TAP` justo, con la flecha alineada al borde del título, y un nombre largo termina en «…» (`.q-back`). El nombre accesible es «Volver a <lugar>». `step_head` la usa para su salida |
| **Medida** | Flecha `chevron-left` `ICON_MD` + el nombre del lugar, size 3, `T.TAP` |
| **Botón** | `ghost`, tinta de acento |
| **Texto** | «‹ Creadores»: el nombre del lugar al que lleva, igual que en el menú (N7). Nunca «Volver» solo |
| **Dónde** | Arriba del título, en el `kicker` de la cabecera; en el celular también. Nunca dentro del cuerpo |
| **Cuándo** | En toda pantalla que se abre desde otra y no está en el menú |
| **Cuándo no** | En una pantalla del menú. «Atrás», entre los pasos de un asistente, es otra cosa: `soft` gris en el pie (§4.5) |
| **Qué cambia** | Hecho en CONS-11 (m-25418613): Datos de tu negocio, Ajustes de chats, Creadores, estilo de tu marca, Galería, las páginas de WhatsApp, Anuncios (resultados, formularios, «cuánto te conviene pagar»), las fichas y Tu semana, «Horario, menú y más», «Tus grupos», «Comentarios», la revisión final de Tu semana y la salida de `step_head`. Desde m-25455919, toda salida «‹ lugar» usa `back_link` |

### 12.3 Fila de filtros

| | |
|---|---|
| **Pieza** | Las primitivas de §5.5: `filter_row` de `choice_chip`, `filter_select`, `clear_filters_button` y `filters_button` (`ui/primitives.py`). Una fila de opciones de una palabra que baja de línea |
| **Medida** | Botones size 2, `T.TAP`, redondos, separación 0,5 rem. La cuenta va dentro, en una etiqueta gris |
| **Botón** | Sin elegir: `soft` gris. Elegida: `soft` de acento con un visto (`check`, `ICON_SM`) y `aria-pressed`. **Nunca `solid`:** una opción elegida es un estado, no la acción de la pantalla (P3). El visto va porque el color solo no basta (P1) |
| **Con muchas opciones** | De seis en adelante, un selector con etiqueta visible, como «Tipo» en Aprobados (`filter_select`). Si hay varios grupos, un botón «Filtros» con la cuenta de los activos, como en Tu semana (`filters_button`) |
| **Salida** | Con un filtro puesto se ve «Quitar filtros», `ghost` gris. Si no queda nada, el aviso de vacío ofrece lo mismo y nunca dice que está libre o al día. No va en una fila de un solo grupo donde siempre hay una opción puesta (Mensajes, el cajón de Tu semana): ahí se sale tocando otra opción |
| **Cuándo** | Para ver menos cosas **de la misma lista** |
| **Cuándo no** | Para pasar a otra lista: eso son pestañas (§12.4). Si la lista está vacía, no hay filtros |
| **Estado** | **Construida:** CONS-8 (m-25418618) |

### 12.4 Pestañas

| | |
|---|---|
| **Pieza** | `tab_strip` (§5.5, `ui/primitives.py`): toda lista hermana: Por responder, Resultados, Promociones por WhatsApp, Por aprobar y Aprobados, entre otras |
| **Medida** | Si la columna mide 800 px o más, `segmented_control` size 3, alto `T.TAP`. Si no, un selector a lo ancho, `T.TAP`, con etiqueta visible («Estás viendo»). Se mide la columna y no la pantalla: con el menú abierto, en una tableta los segmentos no caben y el último queda cortado |
| **Con un chat abierto** | En un celular (menos de 768 px) el selector de Por responder se oculta: el chat ocupa la pantalla con sus últimos mensajes y la caja de respuesta a la vista, y «‹ Por responder» vuelve a la lista y al selector. En una ventana de menos de 500 px de alto y hasta 640 px de ancho (también si el teclado encoge la página) la barra de abajo no aparece mientras haya un chat abierto: ese espacio es de los mensajes (m-25434918) |
| **Botón** | Ninguno: es un control de lugar, no una acción. La pestaña activa va en gris 12 con el vidrio, como la opción del menú |
| **Cuándo** | De dos a cinco listas hermanas en la misma pantalla. La cuenta va en el texto: «Quieren comprar · 3» |
| **Cuándo no** | Para filtrar una lista (§12.3), para pasos (§4.5) o para ir a otra pantalla del menú |
| **Estado** | **Construida:** CONS-9 (m-25418611) |

### 12.5 Aviso de vacío

| | |
|---|---|
| **Pieza** | `empty_state` (`ui/primitives.py`), la que ya usa casi toda la app, dentro de una tarjeta: `card=True` si está suelto en la página. Sin `card` dentro de una tarjeta, cajón, diálogo o panel: nunca una tarjeta dentro de otra |
| **Medida** | Icono `ICON_LG`, título size 5, texto size 2 gris 11 de hasta 440 px, relleno `T.PAD_EMPTY` |
| **Texto** | Título: el hecho («Aún no tienes publicaciones por aprobar»). Cuerpo: qué gana y qué hacer, hasta dos frases (§7.4) |
| **Botón** | Uno, `solid` size 3, `T.TAP`: es la acción de la pantalla |
| **Excepción** | `soft` **solo si la cabecera de esa pantalla ya muestra el botón `solid`**, como en WhatsApp (§11.12-o). También es `soft` «Quitar filtros» o volver, porque no crean nada |
| **Dos acciones** | Solo en dos casos, porque una no reemplaza a la otra. Cuando falta una forma de contacto en la publicación de datos (`no_contact`): «conectar tus redes» y «agregar tu página web» son dos maneras de resolver lo mismo. Cuando no se pudo leer el logo: «subir otro» y, en `soft`, «Reintentar» |
| **Compacto** | Dentro del panel de sugerencias: `compact=True`, sin botón `solid` (§11.7) |
| **Cuándo** | Se leyó bien y no hay nada |
| **Cuándo no** | Si falló la lectura: `retry_callout` (§12.5.1). Mientras carga: skeleton. Un error nunca se dibuja como vacío |
| **Sin revisar** | Antes de la primera revisión no es «Al día»: «Todavía no revisamos tus mensajes», icono `clock`, sin botón; en «Quién te espera», «Sin revisar». Si ninguna cuenta puede leer mensajes, el texto remite al aviso de arriba (reconectar o encender el acceso) (CONS-20) |
| **Estado** | **Construida:** CONS-13 (m-25418615) |

#### 12.5.1 Aviso de error con «Reintentar»

| | |
|---|---|
| **Pieza** | `retry_callout(message, on_retry, *, session_lost=None, loading=False)` (`ui/primitives.py`) |
| **Medida** | El `callout` de error y, debajo, el botón size 3, `T.TAP` |
| **Texto** | Qué pasó, en palabras del dueño (§7.5). El botón dice «Reintentar» |
| **Botón** | Uno, `soft`. `loading` lo deja ocupado mientras se vuelve a leer. Si la sesión se cerró (`session_lost`), dice «Iniciar sesión» y lleva a `/login` |
| **Cuándo** | Falló una lectura, en el lugar donde iría el contenido |
| **Cuándo no** | Repetir no lo arregla (no hay nada que leer, o falta un permiso): se dice qué hacer y se ofrece esa salida |
| **Estado** | **Construida:** CONS-13 (m-25418615) |

#### 12.5.2 «Actualizar»

| | |
|---|---|
| **Pieza** | `refresh_button(on_click, *, label="Actualizar", loading=False, aria_label=None)` (`ui/primitives.py`) |
| **Medida** | Icono `refresh-cw` `ICON_SM` y la palabra, size 2, `T.TAP` |
| **Color** | `ghost`, tono neutro: nunca compite con la acción principal |
| **Texto** | «Actualizar», siempre visible; `aria_label` cuando hace falta decir qué («Actualizar menciones») |
| **Cuándo** | Volver a leer lo que ya está en pantalla |
| **Cuándo no** | Si hace otra cosa (una lectura que se paga, salir de una espera, traer datos de Meta o Pinterest): sus propias palabras |
| **Estado** | **Construida:** CONS-13 (m-25418615) |

### 12.6 Tarjeta de cifra

| | |
|---|---|
| **Pieza** | `stat_card(label, value, tone, hint)` (`ui/primitives.py`). `href`: toda la tarjeta es un enlace. `on_click` + `pressed` + `action`: toda la tarjeta es un botón que filtra, con `aria-pressed`. `badge`: el veredicto junto a la etiqueta. `nested=True`: la cifra dentro de una tarjeta, sin superficie propia |
| **Medida** | Etiqueta size 2 gris 11 · cifra size 7 (28 px) negrita, `q-nums` · ayuda size 1 gris 11. Relleno 1 × 1,25 rem. Columnas: 1 en el celular, 2 desde 640 px y hasta 4 en escritorio |
| **Color** | La cifra en **tinta** del tono; la neutra, en gris 12. En claro, el verde y el ámbar usan el paso 12: con el 10 daban 3,46:1 y 1,71:1 |
| **Botón** | Ninguno adentro. Si abre algo, toda la tarjeta es el enlace: `chevron-right` `ICON_MD` junto a la etiqueta y sube al pasar el ratón |
| **Cuándo** | Un número que el dueño entiende solo, con una etiqueta en sus palabras |
| **Cuándo no** | Para un texto o una fecha (§12.7). Si no se pudo leer, no se pinta «0»: se dice que falta el dato |
| **Qué cambia** | Construida con CONS-14 (m-25418616): Inicio, Resultados, Menciones, Clarity y las cifras de la cuenta leída en el asistente de marca. Ocupa toda su celda, así una fila tiene una sola altura |

### 12.7 Fila de resumen

| | |
|---|---|
| **Pieza** | `summary_row(label, value, action, *, icon, divider)` y `change_button(name, *, on_click, href, missing)` (`ui/primitives.py`). Con `icon` es el encabezado de una sección: icono de marca, etiqueta size 3 negrita y el valor debajo. `kv` queda para el detalle que no se cambia |
| **Medida** | Etiqueta 10 rem gris 11 · valor gris 12 · acción a la derecha, todo size 2, con una línea entre filas. En el celular: etiqueta y acción arriba, valor debajo a lo ancho |
| **Botón** | «Cambiar», `ghost` gris size 2, `T.TAP`, con el nombre completo para el lector de pantalla («Cambiar el horario»). Si falta el dato, «Agregar» (en Tu marca, salvo Logo y las secciones cuyo resumen es un texto fijo) |
| **Cuándo** | Para revisar lo elegido antes de crear, publicar o enviar, y para leer los datos de tu negocio |
| **Cuándo no** | Para una cifra que se compara (§12.6) o para editar ahí mismo: el cambio se hace en su paso |
| **Qué cambia** | Construida con CONS-14 (m-25418616): «Revisa y crea», las respuestas de «¿Cuánto te conviene pagar?», Datos de tu negocio y su tarjeta, y las secciones de Tu marca |

### 12.8 Ancho de lectura

| | |
|---|---|
| **Pieza** | `width="read"` en `page_body` y en `step_frame` (`"full"` por defecto; admite una Var), sobre `T.READ_MAX` (`--q-read-max` en `assets/qualify.css`). Pone `q-body-read` en el cuerpo y limita cada hijo directo; ninguna pantalla escribe su ancho |
| **Medida** | 45 rem (720 px). En el celular, todo el ancho |
| **Lugar** | A la izquierda, alineada con el título (§10.20-5) |
| **Botón** | El principal va al final de la columna: ancho automático en el computador y a lo ancho en el celular. En un paso, el pie termina en el borde derecho de la columna |
| **Cuándo** | Formularios, ajustes, pasos y textos que se leen de corrido |
| **Cuándo no** | Listas, cuadrículas de tarjetas, cifras, calendario, conversaciones y el editor de video: usan todo el ancho |
| **Qué cambia** | Construido con CONS-12 (m-25418614): Tu marca, datos del negocio, publicar un dato, Configuración, el asistente de marca, el editor de formularios, crear desde la Galería, «¿Cuánto te conviene pagar?», el estilo de tus publicaciones, el perfil de WhatsApp y los pasos de Publicar ahora y de Anuncios que son una sola columna |

**Sigue a todo el ancho, y por qué:**

- **Pasos con una cuadrícula o dos columnas:** las versiones del logo, «Ordena tus referentes» y Resultados del asistente de marca (su columna interna conserva su propio máximo, a la izquierda; la tarjeta de las versiones del logo termina donde acaban ellas); en Anuncios, elegir imágenes, productos o videos y la revisión a dos columnas (la del carrusel es una sola: lectura); en Publicar ahora, la galería; el menú de WhatsApp (vista previa al lado).
- **El editor de video de Crear:** 72 rem.
- **Las dos fotos de «¿Se ve bien tu producto?»:** el paso lee a 45 rem, pero el par conserva 32 rem; más ancho deja franjas vacías junto a cada foto.
- **Avisos de un paso ancho** del asistente de marca: se quedan en `T.READ_MAX`.
- **Crear:** el cuerpo del paso lleva al lado el panel «¿Qué creamos?», así que el marco sigue en `full` y solo los campos se limitan a `T.READ_MAX`. Su pie termina en el borde del panel, donde termina ese conjunto.
- **No son formularios de página:** listas y cuadrículas (formas de pago en los ajustes de chats, códigos QR, promociones por WhatsApp, la lista de formularios), cajones y diálogos.

### 12.9 Cuatro respuestas del fundador (2026-12-27)

1. **El botón que abre una acción destructiva va en gris** (`soft`). El rojo sale solo en la
   confirmación, para que signifique «aquí ya se borra». Hoy algunos botones siguen en rojo
   (por ejemplo «Detener promoción» en `whatsapp_tab_campaigns.py:905`). Ninguna historia los cambia todavía.
2. **Ningún otro control mide 32 px en el computador,** además de las filas del menú: 44 px en todas
   partes.
3. **El ancho de lectura es de 45 rem,** una sola medida. Reemplaza los 34 rem que usan hoy la
   mayoría de los formularios y §11.12-v. **Construida:** CONS-12 (m-25418614), §12.8.
4. **En la barra de abajo del celular, el lugar activo también va en gris 12,** igual que en el menú
   (§10.20-2). Hoy sigue en verde (`.q-bottom-cell` en `assets/qualify.css`). Ninguna historia lo
   cambia todavía.

### 12.10 Excepciones (m-25455919)

Aquí la pieza compartida no aplica. Las que la prueba de §9.1.1 vería están en su `_ALLOWED`.

| Excepción | Motivo |
|---|---|
| La barra de confirmación del cajón de Tu semana y la fila de etiquetas del calendario | preguntan en el mismo lugar, dentro de un panel; la respuesta segura dice «Cancelar» |
| Flechas de paginador, semana, cuadro de video, diapositiva y categoría | recorren, no vuelven a una pantalla («Atrás» del corte de video retrocede un cuadro) |
| `segmented_control` que elige un valor o una forma de ver, y el tablero de referentes | no es una lista hermana ni un filtro |
| Acordeones de varias secciones | `fold` es una sola sección |
| Los selectores de número de WhatsApp | eligen de qué negocio se habla, no filtran |
| Reintentar una acción que puede cobrar (generar de nuevo, leer otra vez a un creador) | repite la acción, no una lectura: no es `retry_callout` |
| La espera de «Ideas para tus reels» | ocupa el lugar del vacío, pero es un trabajo en curso |
| Los pasos de Seguimientos (`followups_page.py`) | van dentro de cada tarjeta de una lista (§4.5) |

