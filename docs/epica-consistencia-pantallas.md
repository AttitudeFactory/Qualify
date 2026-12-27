# Épica — Que todas las pantallas se vean y funcionen igual

`[v2 · 2026-12-27 · sin construir · 7 decisiones firmadas por el fundador, §4]` · **Meegle:** Feature [m-25418600](https://project.larksuite.com/5h2wsx/story/detail/25418600) con 30 historias enlazadas por el campo Feature.

**Origen:** pedido del fundador (2026-12-26): «corre una auditoria de todas nuestras pantallas con impeccable para crear una epica con todas las mejoras a nuestro design system y las pantallas, no quiero perder la consistencia del diseño a traves de las pantallas».

**Restricciones firmadas que respetan todas las historias:** vidrio líquido, paleta verde y gris, fondo con luz, oscuro por defecto, IBM Plex y la barra de abajo en el celular. Nada se publica ni se envía sin un toque del dueño. Toda pieza nueva se muestra en `/design` en el mismo PR. Donde Impeccable y [`design-system.md`](design-system.md) no coinciden, gana el nuestro.

**Toda historia de pantalla incluye además:** revisión de experiencia antes del PR, captura a 360 px y en computador, en claro y en oscuro, y `just ci-lint` y `just ci-test` en verde.

## 1. Qué encontró la auditoría

Se revisaron unas 55 pantallas y estados con Impeccable sobre la app corriendo con datos de prueba, en celular y computador; 16 de ellas también en tema claro. El promedio es de unos **26 puntos sobre 40**. El puntaje sirve para comparar entre pantallas y con la auditoría final; no es una medida de clientes.

| Zona | Puntajes |
|---|---|
| Atender | Mensajes 21 · Quieren comprar 26 · Comentarios 24 · Interesados 21 · Ajustes de chats: 26 a 31 |
| WhatsApp | Promociones 25 · Plantillas 24 · Resultados 23 |
| Inicio y datos | Inicio 28 · Resultados 29 · Menciones 27 · Página web 28 · Reels 26 |
| Creadores | Lista 28 · Comparar 24 · No existe 23 |
| Crear y publicar | Crear 23, paso 2 21 · Con tus datos 25 · Publicar 28 · Historia 23 · Por aprobar 23 · **Aprobados 19** · **Revisar publicación 19** |
| Tu semana | Calendario 24 · Nueva 22 |
| Galería y anuncios | Galería 22 · Promociones 27 · Formularios 25 · Perfil 27 |
| Marca y cuenta | Tu marca 21 · Datos de tu negocio 30 · Estilo 24 · Manual 26 · Conectar 23 · Tus redes 23 · Configuración 28 |
| Acceso | Entrar 27 · Olvidé 31 · Registro 28 · Contraseña nueva 24 · 404 33 |

**Lo que se repite en toda la app:**

1. **Textos que cuesta leer.** El gris de ayuda da entre 2,9 y 4,1:1 en más de 39 pantallas, y la letra blanca sobre el botón verde entre 2,4 y 4,9:1. El mínimo es 4,5:1.
2. **No se lee en qué pantalla estás.** La opción activa del menú da 3,2:1 calculado, y menos sobre la imagen.
3. **La misma pieza, armada varias veces.** «Volver» tiene al menos 10 versiones, «Actualizar» 5, la tarjeta de cifra 4 y las pestañas 3.
4. **Medidas sueltas.** Hay 17 medidas de icono escritas a mano, más de 100 anchos propios y títulos de 18, 24, 28 y 35 px.
5. **Muchos botones principales a la vez.** Hasta 16 rellenos en una pantalla.

**Lo que ya está bien y se copia:** un solo título principal por pantalla, tarjetas de 20 px, insignias parejas, ninguna pantalla se desborda en el celular, el pie de Publicar que dice qué falta, las filas de Ajustes de chats, la lista «Estás viendo», las tarjetas de Datos de tu negocio y la lista de Tu semana en el celular.

**Lo que no cubrió:** uso con teclado y con lector de pantalla, ventanas y cajones abiertos, un chat abierto en esta ronda, `/cambiar`, `/elegir-negocio` con varios negocios, la ficha real de una promoción o de un creador, `/drafts/[id]/promote`, `/create/datos/<tipo>`, el paso 2 de Publicar y los pasos 3 en adelante. De `/brand/manual` (paso 1) y `/brand/connect` solo se vio la carga. Eso va en CONS-30.

**Qué tan firme es cada causa:** un arquitecto revisó las historias contra el código. No revisó la causa de CONS-23 ni la de CONS-25: hay que confirmarlas al empezar. La doble arroba de CONS-24 solo se vio con datos de prueba.

## 2. Historias

| Ticket | ID | Historia | Prioridad | Tamaño | Área | Bloqueada por (CONS-) |
|---|---|---|---|---|---|---|
| [m-25418603](https://project.larksuite.com/5h2wsx/issue/detail/25418603) | `CONS-1` | Sistema de diseño: dejar firmadas las recetas únicas antes de tocar las pantallas | P1 | S | ux-designer + aprobación del fundador | — |
| [m-25386971](https://project.larksuite.com/5h2wsx/issue/detail/25386971) | `CONS-2` | Toda la app: el gris de los textos de ayuda no contrasta lo suficiente | P2 (propuesta: P1) | S | reflex-ui-engineer | — |
| [m-25418607](https://project.larksuite.com/5h2wsx/issue/detail/25418607) | `CONS-3` | Menú: que se lea en qué pantalla estás | P1 | S | reflex-ui-engineer | 1 |
| [m-25418608](https://project.larksuite.com/5h2wsx/issue/detail/25418608) | `CONS-4` | Botones de color: que la letra blanca se lea en claro y en oscuro | P1 | M | reflex-ui-engineer + ux-designer | 1 |
| [m-25418609](https://project.larksuite.com/5h2wsx/issue/detail/25418609) | `CONS-5` | Tema claro: que se lean los enlaces verdes y los avisos ámbar | P2 | S | reflex-ui-engineer | 1, 2 |
| [m-25418604](https://project.larksuite.com/5h2wsx/issue/detail/25418604) | `CONS-6` | Sistema de diseño: una prueba que impida que las pantallas se vuelvan a separar | P1 | M | reflex-ui-engineer | — |
| [m-25418610](https://project.larksuite.com/5h2wsx/issue/detail/25418610) | `CONS-7` | Botones: iconos de la misma medida y ningún enlace con un botón adentro | P1 | M | reflex-ui-engineer | 1, 6 |
| [m-25418618](https://project.larksuite.com/5h2wsx/issue/detail/25418618) | `CONS-8` | Filtros: la misma fila y el mismo color de opción elegida en todas las pantallas | P2 | M | reflex-ui-engineer | 1, 6, 7 |
| [m-25418611](https://project.larksuite.com/5h2wsx/issue/detail/25418611) | `CONS-9` | Pestañas: una sola pieza para Por responder, Resultados y WhatsApp | P2 | S | reflex-ui-engineer | 1, 6 |
| [m-25418612](https://project.larksuite.com/5h2wsx/issue/detail/25418612) | `CONS-10` | Cabecera: el mismo tamaño de título y la acción principal en el mismo lugar | P1 | M | reflex-ui-engineer | 1, 6 |
| [m-25418613](https://project.larksuite.com/5h2wsx/issue/detail/25418613) | `CONS-11` | Volver: el mismo enlace, con el nombre del lugar al que lleva, en todas las pantallas | P2 | S | reflex-ui-engineer | 1, 6 |
| [m-25418614](https://project.larksuite.com/5h2wsx/issue/detail/25418614) | `CONS-12` | Ancho de lectura: que los formularios y ajustes usen la misma columna | P2 | M | reflex-ui-engineer | 1, 6 |
| [m-25418615](https://project.larksuite.com/5h2wsx/issue/detail/25418615) | `CONS-13` | Avisos de vacío, error y actualizar: una sola forma en todas las pantallas | P2 | L | reflex-ui-engineer | 1, 6 |
| [m-25418616](https://project.larksuite.com/5h2wsx/issue/detail/25418616) | `CONS-14` | Tarjetas de cifras y filas de resumen: una sola pieza para cada una | P2 | M | reflex-ui-engineer | 1, 6 |
| [m-25418619](https://project.larksuite.com/5h2wsx/issue/detail/25418619) | `CONS-15` | Pasos: que todos los recorridos tengan la misma cabeza, el mismo pie y digan qué falta | P2 | S | reflex-ui-engineer | 10 |
| [m-25418620](https://project.larksuite.com/5h2wsx/issue/detail/25418620) | `CONS-16` | Tarjetas con acciones: un solo botón relleno por pantalla y «Descartar» siempre al final | P1 | M | reflex-ui-engineer | 1, 6, 7 |
| [m-25418617](https://project.larksuite.com/5h2wsx/issue/detail/25418617) | `CONS-17` | Palabras: el mismo nombre para lo mismo y una sola manera de decir «Pronto» | P2 | S | ux-designer + reflex-ui-engineer | 1, 6 |
| [m-25418622](https://project.larksuite.com/5h2wsx/issue/detail/25418622) | `CONS-18` | Revisar publicación: «Aprobar» siempre a la vista y la pantalla en el orden en que se decide | P1 | L | reflex-ui-engineer | 16, 17 |
| [m-25418605](https://project.larksuite.com/5h2wsx/issue/detail/25418605) | `CONS-19` | Revisar publicación: las horas no se pasan a la zona horaria del negocio | P1 | S | creative-engineer | — |
| [m-25418623](https://project.larksuite.com/5h2wsx/issue/detail/25418623) | `CONS-20` | Por responder: que diga una sola cosa sobre lo que falta | P1 | M | reflex-ui-engineer | 9, 13, 16 |
| [m-25418630](https://project.larksuite.com/5h2wsx/issue/detail/25418630) | `CONS-21` | Chats: cabeza más corta y cuadro de respuesta ordenado en el celular | P2 | M | reflex-ui-engineer | 20 |
| [m-25418624](https://project.larksuite.com/5h2wsx/issue/detail/25418624) | `CONS-22` | Por aprobar y Aprobados: quitar avisos y números repetidos en las tarjetas | P2 | S | reflex-ui-engineer | 8, 16, 17 |
| [m-25418625](https://project.larksuite.com/5h2wsx/issue/detail/25418625) | `CONS-23` | Crear publicación: que todo quepa en el computador con el panel abierto y sin huecos en el celular | P2 | M | creative-engineer + reflex-ui-engineer | 15 |
| [m-25418626](https://project.larksuite.com/5h2wsx/issue/detail/25418626) | `CONS-24` | Publicar historia y Tu semana: nombres claros y cuentas sin doble arroba | P2 | S | reflex-ui-engineer | 17 |
| [m-25418627](https://project.larksuite.com/5h2wsx/issue/detail/25418627) | `CONS-25` | Galería: ver los productos apenas se entra | P2 | S | reflex-ui-engineer | 16 |
| [m-25418606](https://project.larksuite.com/5h2wsx/issue/detail/25418606) | `CONS-26` | Configuración y contraseña nueva: quitar un texto que ya no es cierto y un rojo sin error | P1 | S | reflex-ui-engineer | — |
| [m-25418628](https://project.larksuite.com/5h2wsx/issue/detail/25418628) | `CONS-27` | Tu marca: un solo logo, un solo botón principal y textos que inviten a completarla | P2 | M | reflex-ui-engineer | 10, 11, 14, 16 |
| [m-25418621](https://project.larksuite.com/5h2wsx/issue/detail/25418621) | `CONS-28` | Inicio y Resultados: cada cifra una vez y avisos que digan qué hacer | P2 | M | reflex-ui-engineer | 13, 14 |
| [m-25418629](https://project.larksuite.com/5h2wsx/issue/detail/25418629) | `CONS-29` | Tus redes: explicar el permiso una vez y dejar un solo camino para volver a conectar | P2 | S | reflex-ui-engineer | 13, 16 |
| [m-25418631](https://project.larksuite.com/5h2wsx/issue/detail/25418631) | `CONS-30` | Cierre: repetir la auditoría con las mismas medidas y revisar lo que faltó | P2 | M | ux-designer | todas |

CONS-2 ya existía y se sumó a la épica. m-25389301 pide lo mismo: se cierra cuando salga.

## 3. Orden

1. **Ya, en paralelo:** CONS-1 (decisiones y recetas), CONS-2 (gris), CONS-6 (prueba), CONS-19 (hora) y CONS-26 (textos). No esperan nada. CONS-1 pasa a `design-system.md` las decisiones ya firmadas (§4). Las recetas quedaron aprobadas el 2026-12-27 (`design-system.md` §12): CONS-7 y las siguientes ya pueden empezar.
2. **Base, una sola persona y en serie:** CONS-3, 4 y 5 → CONS-7 → CONS-8, 9, 11, 12, 13 y 14 → CONS-10. Casi todas tocan `assets/qualify.css`, `Qualify/ui/layout.py`, `Qualify/ui/primitives.py`, `Qualify/ui/__init__.py` y `Qualify/styleguide_page.py`: en paralelo chocan.
3. **Pantallas, en paralelo por zona:**
   - Atender: CONS-20 → CONS-21.
   - Inicio, Resultados y Tus redes: CONS-28 y CONS-29.
   - Tu marca: CONS-27.
   - Crear y Tu semana: CONS-15 → CONS-23; CONS-17 → CONS-24.
   - Publicaciones: CONS-16 → CONS-17 → CONS-22 → CONS-18, en serie, porque todas tocan `creative_pages.py`. CONS-8 y CONS-19 también tocan ese archivo.
   - Galería: CONS-25, coordinada con m-25414879.
4. **Cierre:** CONS-30.

Las historias de pantalla usan las piezas de la base; no crean versiones propias. Si a una pieza le falta algo, se cambia la pieza.

## 4. Decisiones del fundador (firmadas el 2026-12-27)

El fundador aprobó las siete recomendaciones. CONS-1 las escribe en [`design-system.md`](design-system.md); hasta entonces, donde ese documento diga otra cosa, vale esta tabla.

| # | Pregunta | Decisión | Se aplica en |
|---|---|---|---|
| 1 | ¿Cómo se hace legible el botón relleno? | **Letra blanca y un verde más oscuro:** paso 11 en claro (4,56:1) y paso 8 en oscuro (4,89:1). Se descartó la letra casi negra | CONS-4 |
| 2 | ¿De qué color va la opción activa del menú? | **Gris 12** (blanca en el tema oscuro), no verde: la cápsula ya marca cuál es. Reemplaza lo firmado en `design-system.md` §11.2 | CONS-3 |
| 3 | En una lista, ¿el botón que se repite va suave? | **Suave.** El relleno queda para una sola acción por pantalla. Reemplaza §11.12-k, que pedía «Revisar» relleno en Por aprobar | CONS-16 |
| 4 | ¿Cómo se llama «Nueva publicación» en Tu semana? | **«Programar publicación»** | CONS-17 |
| 5 | En el computador, ¿dónde va la columna de formularios? | **A la izquierda**, alineada con el título | CONS-12 |
| 6 | ¿Qué tono usan los textos verdes y ámbar del tema claro? | **Paso 12.** No se agregan colores | CONS-5 |
| 7 | ¿Cómo se escriben los precios en los chats? | **«$45.000 COP»**, como en el resto de la app, no «COP 45.000» | m-25418785 |

## 5. Fuera de esta épica

- Funciones nuevas o cambiar qué se pide en cada paso.
- Lo que ya tiene ticket: presión y burbuja de los botones (m-24955824), centrar el botón sin «Atrás» (m-25388765), motivo del error junto a «Aprobar» (m-25382386), «Cancelar» sin preguntar (m-25386973), «Cambiar textos» (m-25388182), «Brand Kit» en los avisos (m-25388392), «0 versiones del logo» (m-25389919) y «Desconectar» en el celular (m-25143236).

**Épicas relacionadas:** [navegación y experiencia](epica-ux-navegacion-experiencia.md), [pasos y navegación interna](epica-ux-pasos-navegacion-interna.md), [bandeja única](epica-bandeja-unica.md) y [Conectores a Contenido, con la Galería](epicas-conectores-a-contenido.md).
