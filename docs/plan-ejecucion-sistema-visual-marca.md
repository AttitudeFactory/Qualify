# Plan de ejecución: sistema visual de la marca y pendientes de imagen

Estado: **aprobado para la noche del 2026-12-20** (abrir PRs, sin fusionar); el resto es propuesta.
`main` en `b6817d70`. Revisado el mismo día por un
arquitecto independiente.
Fuentes: [épica](epica-sistema-visual-marca.md), [ADR 52](adr-52-estilo-de-marca-versionado.md),
[decisión de recorte](decision-recorte-de-producto.md) y el estado de Meegle del mismo día.

## Alcance

34 tickets:

- 24 historias de construcción de la épica m-25042540.
- 2 dependencias de fuera de la épica: m-25017300 (datos del negocio) y m-25017301 (destacados).
- 5 pendientes de imagen: m-25017286, m-25017287, m-25017288, m-25017292, m-25017293.
- 3 que solo hay que cerrar (su trabajo ya está en `main`): m-25040499, m-25041793, m-25042157.

## Cómo se ejecuta cada historia

1. `lector` (Haiku) reúne el contexto para el encargo.
2. Si hay pantalla: `ux-designer` (Opus) propone el paso a paso antes de escribir código.
3. Construye un solo agente, en su propio worktree y con su propia rama.
4. Pruebas dirigidas en local; la suite completa la corre el CI del PR.
5. Revisión independiente (`review-agent`; en Opus para m-25042544, m-25192165, m-25192166,
   m-25042551 y m-25042555) y revisión UX.
6. El hilo principal abre el PR. **Se fusiona solo con el sí del fundador para ese PR.**

Modelo del constructor: `programador` (Sonnet) cuando el diseño ya está decidido; agente de área
(Opus) cuando queda una decisión de diseño abierta. Máximo 3 constructores a la vez.

## Estrategia de fusión

Dos hechos que la fijan:

- **Cada fusión a `main` se despliega sola en producción** (`QUALIFY_AUTO_DEPLOY=true`).
- **El CI solo corre en PRs que apuntan a `main`.** Un PR contra otra rama, o una rama de
  integración, se queda sin CI.

Por eso:

1. **PRs en cadena, todos contra `main`.** Una historia que depende de otra sin fusionar sale de la
   rama de su dependencia. El CI corre igual y, como `just merge` crea commits de fusión, no hay que
   rehacer la rama hija al fusionar la madre. Mientras tanto el PR hijo muestra también los cambios
   de la madre.
2. **Cadenas de hasta 3.** Una corrección en la madre hay que bajarla a las hijas.
3. **Las migraciones van en una sola cadena**, para que no se disputen el número.
4. **Se fusiona en orden, con el sí del fundador para cada PR** (puede nombrar varios en un
   mensaje). Después de cada fusión se comprueba el despliegue antes de la siguiente.
5. **Lo que el cliente ve o lo que gasta queda detrás de `QUALIFY_BRAND_STYLE`, apagado**
   (propuesta): m-25042551 (recorte pagado al subir cada foto), m-25042552 (lanzaría una ronda de
   propuestas a cada negocio con logo y foto limpia de un producto), m-25042557 y m-25195547 (bloquea crear).

Descartado: una rama de integración (sin CI, una revisión gigante y un solo despliegue con todo).

## Olas

Una ola empieza cuando sus dependencias están listas; no hace falta que la anterior termine entera.

### Ola 0 — preparar

| Ticket | Qué | Agente | Espera |
|---|---|---|---|
| — | Corregir la épica: orden, quién crea `cutout_id`, el disparador de borrado de medios, el tipo de trabajo `brand_style_round`, qué PR escribe la tabla de precios v11 y el interruptor | `programador` | — |
| m-25040499, m-25041793, m-25042157 | Cerrar en Meegle | hilo principal | — |
| m-25017301 | ¿La API de Instagram publica destacados? Documentación | `principal-architect` | — (publicar una prueba pide un sí aparte) |

### Ola 1 — puede empezar ya

| Ticket | Qué | Agente | Diseño | Espera |
|---|---|---|---|---|
| m-25042544 | Esquema v1, validador y control de render | `programador` | decidido | — |
| m-25042541 | El precio del catálogo en la imagen | `programador` | decidido | — |
| m-25195038 | Logo desde la red social; **parte de «Usar mi foto de perfil», que ya existe** | `creative-engineer` + `ux-designer` | abierto | — |
| m-25042551 | Recorte de producto: (a) migración, trabajo y precio; (b) pantalla de aprobación | `creative-engineer` + `ux-designer` | abierto | la migración (a) espera a m-25192165; cierra con m-25192168 |
| m-25192168 | Confirmar clave y sombras del recorte | `data-scientist-fde` | decidido | **tope** y qué fotos |
| m-25195545 | Propuestas con fotos de las redes: **medida el 2026-12-22** (SISVIS-003) | `data-scientist-fde` | decidido: F3 enmendada | que el fundador diga cuáles publicaría |
| m-25195544 | Segundo precio de referencia | `ux-designer`, luego `programador` | abierto | **¿existe y dónde va?** |

### Ola 2 — con el esquema

| Ticket | Qué | Agente | Diseño | Espera |
|---|---|---|---|---|
| m-25042547 | `brand_still` en producción: (a) plantilla, contrato y 422; (b) fuentes; (c) regresión de Bianki y memoria | `creative-engineer` | abierto | m-25042544; (c) espera el «publicable» y el permiso de los originales |
| m-25017286 | «Usar mi foto» (crea `piece_media_refs`) | `programador` | decidido | m-25042541 |
| m-25192165 | Tablas del estilo con RLS | `programador` | decidido (ADR 52 §2.4) | m-25042544, m-25017286 (comparten disparador) |
| m-25017288 | Cambiar el texto sin generar otra foto | `programador` | decidido | m-25017286 |

### Ola 3 — con las tablas y `brand_still`

| Ticket | Qué | Agente | Diseño | Espera |
|---|---|---|---|---|
| m-25042546 | Bianki usa su estilo actual | `programador` | decidido | aprobación lado a lado; cargar en producción |
| m-25042550 | Claude elige la receta | `creative-engineer` + `data-scientist-fde` | abierto | **tope** |
| m-25042555 | La IA propone cuatro estilos | `creative-engineer` + `data-scientist-fde` | abierto | **tope** |
| m-25042545 | Volver a un estilo anterior | `ux-designer`, luego `programador` | abierto | m-25192165 |

### Ola 4 — las piezas salen con la marca

| Ticket | Qué | Agente | Diseño | Espera |
|---|---|---|---|---|
| m-25192166 | La capa usa `brand_still` | `creative-engineer` | abierto | m-25192165, m-25042547, m-25042550, m-25042551 (migración); al fusionarse queda apagado; **se enciende después de la ola 6**, con un sí |
| m-25042552 | Con el logo **y una foto limpia de un producto** se disparan las propuestas; sin foto, se le pide al dueño (F3 enmendada el 2026-12-22) y no corre ninguna ronda pagada *(nuestro)* | `programador` | decidido; el texto que pide la foto, `ux-designer` | m-25192165, m-25042555, m-25195038 |
| m-25042566 | Ajustes de un toque | `ux-designer`, luego `programador` | abierto (qué cambia cada botón) | m-25042545, m-25042547 |
| m-25017300 | Datos del negocio en un solo lugar (toca pagos y ubicación en uso) | `backend-engineer`, luego `programador` | abierto | — |

### Ola 5 — el cliente ve propuestas

| Ticket | Qué | Agente | Diseño | Espera |
|---|---|---|---|---|
| m-25042557 | «¿Cómo se vería tu marca?»: (a) lectura; (b) pantalla | `ux-designer` + `reflex-ui-engineer` | abierto | m-25042552, m-25042555 |
| m-25042561 | Plantillas con datos reales, un PR por plantilla | `creative-engineer` | abierto | m-25192166, m-25017300 |

### Ola 6 — elegir antes de crear

| Ticket | Qué | Agente | Diseño | Espera |
|---|---|---|---|---|
| m-25195547 | Elegir estilo antes de crear (bloqueo, solo con el interruptor encendido) | `programador` | decidido | m-25042557, m-25192166 |
| m-25042560 | Negocios existentes llegan a su estilo | `programador` | decidido | m-25042557 |
| m-25042563 | «Plantillas» muestra mi kit | `ux-designer`, luego `programador` | abierto | m-25192166, m-25042561 |
| m-25017287 | Claude revisa la imagen y la corrige una vez | `creative-engineer` | abierto | m-25192166; **tope** |

**Encendido** *(propuesta)*: `QUALIFY_BRAND_STYLE` se enciende una sola vez, para todos, cuando
m-25192166, m-25042557, m-25195547 y m-25042560 estén en producción. Así nadie ve la pantalla de
propuestas ni el bloqueo antes de tiempo, y se cumplen F4 y F10.

### Ola 7 — lo último

| Ticket | Qué | Agente | Diseño | Espera |
|---|---|---|---|---|
| m-25042562 | Destacados y portadas | `programador` | decidido | m-25042547, m-25017301 |
| m-25042564 | Mural 3×3 | `creative-engineer` | abierto | m-25192166 |
| m-25042565 | Siete historias diarias | `creative-engineer` | abierto | m-25192166 |
| m-25017293 | Quitar Pillow | `programador` | decidido | **`brand_still` estable en producción**: hoy Pillow es la salida si hay que apagar |
| m-25017292 | Comparación de pipelines y modelos | `data-scientist-fde` | decidido | **tope**; quizá ya no aplica |

m-25017301, resultado (2026-12-21, solo documentación, sin prueba en vivo): la API de Instagram no
permite crear destacados, agregarles historias ni poner portadas; sí publica historias. Para
m-25042562: Qualify genera íconos y portadas para descargar y guía al dueño a ponerlos a mano.
Fuente: `developers.facebook.com/docs/instagram-platform/content-publishing/` y las referencias
`ig-user/media` e `ig-user/stories`.

## Colas que nunca van en paralelo

| Zona compartida | Orden |
|---|---|
| Capa y composición de imagen (`image_pipeline/`) | 25042541 → 25017286 → 25017288 → 25042550 → 25192166 → 25017287 → 25017293 |
| Migraciones (cabeza `0197`; el número se fija al fusionar) | 25017286 → 25192165 → 25042551 → 25042555 → 25192166; m-25195544 y m-25017300 se encadenan al final |
| `creative_jobs.kind` y sus `CHECK` | 25042551 → 25042555. Escritas las dos sobre `0197`, la segunda borra el tipo de la primera sin que nada avise |
| Tabla de precios | 25042551 crea la v11 → 25042555 crea la v12 |
| Plantillas y contrato de render | 25042547 → 25042546 → 25042562 → 25042564 → 25042565 |
| Pantallas de «Tu marca» y «Crear» | 25195038 → 25042545 → 25017300 → 25042552 → 25042566 → 25042557 → 25195547 → 25042560 |
| Pantalla de catálogo | 25042551 → 25195544 |

## Esta noche (sin el fundador)

Se abren PRs revisados y con CI verde. **No se fusiona, no se despliega, no se toca producción y no
hay llamadas pagadas.**

| Cadena | Historias, en orden |
|---|---|
| Estilo | m-25042544 → m-25042547 (a) y (b), sin archivos de Bianki |
| Imagen y tablas | m-25042541 → m-25017286 → m-25017288; m-25192165 sale de m-25017286 y m-25042544 |
| Sueltas | corrección de la épica; m-25195038; investigación de m-25017301 |

Si una historia pide una respuesta del fundador, se anota la pregunta y se sigue con otra. El avance
queda en `.claude/sprint-state-2026-12-20-sistema-visual.md`.

## El código del prototipo

No está en `main`. Vivía en `spike/m-25042530-sistema-visual-marca`, que se retiró de GitHub el
2026-12-24. El fundador guarda una copia privada: el código que falte se le pide. La rama no se
vuelve a subir ni se fusiona: cada historia **copia los archivos
que le tocan**, revisando que no lleven nombres de negocios ni archivos de clientes.
m-25042530 se cierra cuando lo útil esté copiado.

## Decisiones tomadas el 2026-12-21

| Tema | Decisión del fundador |
|---|---|
| Precio en la imagen (m-25042541) | Se imprime el precio que el dueño escribió al crear. Un carrusel solo con fotos propias o videos sale sin precio en la imagen, por ahora. |
| «Usar mi foto» (m-25017286) | No gasta creaciones (ADR 49 #12) y queda sin tope diario por ahora. Se acepta el bloqueo por disparadores con llaves en `CASCADE`, en vez del `RESTRICT` del ADR 49. |
| Tablas del estilo (m-25192165) | Firmada la enmienda del ADR 52 §2.4. El aviso «Escríbenos y te ayudamos a cambiarla» queda mientras no exista la pantalla. |
| Fuentes (m-25042547) | Paquetes `@fontsource/*`; descarga autorizada. |
| «Cambiar textos» (m-25017288) | El precio no se cambia ahí. |
| Logo (m-25195038) | El comportamiento del PR queda así; una foto que no es logo no aporta colores. |
| Estilo portado (m-25042546) | Eximido de la regla de contraste; la regla estricta sigue para lo que proponga la IA. |
| Archivos del cliente | No entran al repositorio; la regresión con archivos reales se corre en local. |

## Decisiones pendientes

| Cuándo | Decisión | Recomendación |
|---|---|---|
| Antes de fusionar m-25042551 | Interruptor para lo que el cliente ve o gasta | Sí, `QUALIFY_BRAND_STYLE` apagado |
| Antes de m-25042547 (c) | Ver el Bianki portado lado a lado | Mirarlo antes de cargarlo |
| Antes de cada medición | Topes y datos: m-25192168 (US$1), m-25195545 (hecha el 2026-12-22: US$1,50 autorizados, US$0,74 gastados), m-25042550, m-25042555, m-25017287 | Uno a uno |
| Antes de m-25195544 | ¿Se guarda un segundo precio por producto, como lo escriba el dueño? | Sí, campo opcional, después |
| Antes de las pantallas | Nombre para el cliente de «estilo» | Lo propone UX y se confirma al ver la pantalla |
| Antes de m-25042566 | Qué cambian «Más color», «Otra letra» y «Otro fondo» | Decidirlo entonces |
| Antes de m-25017292 | ¿Sigue teniendo sentido? | Aplazarlo |
| Sin prisa | ¿Facebook es origen del logo? | No |
| Tras la ola 6 | Encender `brand_still` para todos | Tras la verificación previa |
