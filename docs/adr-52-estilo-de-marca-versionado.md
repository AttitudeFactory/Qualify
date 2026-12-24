# ADR 52 — Estilo de la marca versionado: datos inmutables, propuestas de la IA, `brand_still` y recorte del producto

**Estado:** `[FIRMADO — Herwin Rey (fundador), 2026-12-01]` («sí, lo firmo») · redactado por
principal-architect el 2026-11-30, actualizado el 2026-12-01 tras una revisión independiente
(candado del recorte, llaves de idempotencia por negocio, referencias a assets, disparo automático
una sola vez, etiquetas de evidencia). **Lo firmado es la arquitectura de §2.** Las respuestas que
dio el mismo día a las preguntas abiertas están en «Decisiones del fundador (2026-12-01)», justo
abajo, y mandan sobre cualquier texto de este documento que diga «pregunta abierta».
**Épica:** m-25042540 (`docs/epica-sistema-visual-marca.md`) · **Spike:** m-25042530 (rama
`spike/m-25042530-sistema-visual-marca`) · **Recorte:** m-25042543 / m-25042551
(`docs/decision-recorte-de-producto.md`, `[FIRMADO]`).
**Historias que se construyen sobre él:** m-25042544, m-25042545, m-25042546, m-25042547,
m-25042548, m-25042550, m-25042551, m-25042552, m-25042555, m-25042557.
**Numeración:** comprobado contra `main` el 2026-11-30: no hay `docs/adr-51-*` ni `docs/adr-52-*`,
ni filas 51/52 en §6 de `docs/arquitectura.md` en `main` ni en ninguna rama remota reciente. El
**51** está reservado por nombre en `docs/diseno-referencias-rubro.md` (referencias por rubro de
anuncios) y en `docs/index.md`. Esta decisión es la **52**.

## Decisiones del fundador (2026-12-01)

Herwin Rey firmó este ADR el 2026-12-01 y ese día respondió, una por una, las preguntas abiertas.
La columna de decisión lleva solo lo que él dijo. Lo que venía en el texto de la opción que eligió
va marcado *(parte de la opción que eligió)*; lo que agregamos nosotros, *(nuestro)*.

| # | Pregunta | Decisión del fundador (2026-12-01) |
|---|---|---|
| F0 | D · Firma | **Firmado** («sí, lo firmo»): la arquitectura de §2. |
| F1 | 8 · Componente de precio | El estilo de una marca **puede traer su propio componente de precio** (banderín, etiqueta, sello), como el de Bianki. La regla del 2026-11-14 (el precio como línea de texto, nunca pastilla ni botón) **sigue para los 7 diseños genéricos de `layer_still`**. El precio **siempre sale del catálogo**, nunca lo escribe el modelo; una pieza con precio nunca sale sin él. |
| F2 | 8 · Segunda moneda | La imagen puede mostrar el precio en una segunda moneda (la «REF 6,50» de Bianki) **solo si el negocio la tiene cargada**, mostrada como el dueño la escribió; **nunca convertida con una tasa** ni escrita por el modelo. Hecho del código [V, 2026-12-01]: el catálogo guarda **un solo precio** por producto (`price_amount` + `price_currency`, `packages/api/src/qualify_api/catalog/models.py`), así que los flyers de Bianki salen **sin la línea «REF»** hasta que exista un segundo precio de referencia. *(nuestro)* Cómo guardarlo es una propuesta nuestra para cumplir F2, pendiente de diseño en m-25195544. |
| F3 | 1 · Datos mínimos | **Enmendada el 2026-12-22 (ver «Enmienda a F3», abajo): el logo sigue siendo obligatorio y, si no hay una foto limpia de un producto, se le pide al dueño antes de proponer estilos.** Texto del 2026-12-01, reemplazado en lo que contradiga la enmienda: «solo logo, pues el brand kit debe extraer automático los colores y datos de la marca de sus redes sociales». Lo mínimo que el dueño debe tener es **el logo**; colores y datos de la marca los saca la identidad de marca de sus redes. Si el negocio no tiene productos cargados, las propuestas se muestran con **fotos de sus redes** («puede ser instagram o tiktok»). *(nuestro)* La pieza con precio aparece cuando exista un producto con precio. **Sin probar:** nunca se generaron propuestas con fotos de las redes en vez de fotos del catálogo (medición previa m-25195545). Ticket relacionado del mismo día: m-25195038 (el logo propuesto desde la foto de perfil): de una foto de perfil que no es un logo no se proponen colores ni logo, se le pide al dueño que suba su logo. *(nuestro)* Que corra también para los negocios que ya existen es consecuencia nuestra de F9; Facebook queda fuera por ahora por nuestra lectura de «Instagram o TikTok», no por una respuesta directa. |
| F4 | 2 · Bloquear o provisional | **Crear queda bloqueado hasta que el dueño elige su estilo**: antes de su primera imagen, carrusel, historia o plantilla elige en «¿Cómo se vería tu marca?»; **sin estilo provisional**. *(Nuestro, no objetado:)* el bloqueo no aplica a guiones, videos ni a subir a la Galería; tampoco a un negocio que todavía no tiene propuestas (por ejemplo, sin logo), que sigue con los 7 diseños y se le dice qué le falta. |
| F5 | 3 y A · Cuántas y favoritas | **Cuatro** propuestas por ronda. Con «Ver otras opciones», las propuestas que el dueño marcó como favoritas **se quedan a la vista** y llegan cuatro nuevas. *(parte de la opción que eligió)* Las no marcadas salen de la pantalla pero quedan guardadas. |
| F6 | 3 y 9 · Rondas y tope | La primera ronda es **automática y gratis**; el dueño puede pedir **dos rondas más sin costo** (hasta 12 propuestas, sin creaciones); **después, cada ronda extra consume una creación**. |
| F7 | B y E · Modelo y guardia | Las propuestas las genera **Opus 5.5** con una **guardia dura de US$0,50 por ronda**. *(nuestro)* Esfuerzo alto (`high`), como en SISVIS-002, y el modelo como un ajuste que puede cambiar. Límites de la evidencia como dice §2.10 (dos negocios, una corrida cada uno, un juez; sin comparación formal de calidad). |
| F8 | 5 · Creaciones | **No consumen** creaciones ni el recorte del producto ni las plantillas del kit. *(razón de la opción recomendada que eligió)* Las creaciones son para piezas que generan una imagen o un video nuevos, la misma lógica que «Usar mi foto». Diferencia a propósito con las figuritas de producto, que sí consumen. |
| F9 | 7 · Negocios que ya usan Qualify | Llegan a su estilo **igual que los nuevos**. *(parte de la opción que eligió)* Nada de lo ya publicado o programado cambia. *(Nuestro, no objetado:)* Bianki no pasa por la pantalla (su estilo se carga tal cual); un negocio sin logo no queda bloqueado. |
| F10 | C · Encendido | El estilo de la marca se enciende **para todos los negocios a la vez** cuando esté construido (en contra de nuestra recomendación: Bianki → piloto → todos). Polette no tiene negocio en producción según la nota de operación del equipo del 2026-10-24 (alta solo por Lark; el negocio de Polette se eliminó de producción ese día), sin verificar en este cambio, así que no habría piloto de Polette dentro de la aplicación. *(nuestro)* Consecuencia: sin encendido gradual, el peso lo lleva la verificación antes de encender (corridas de punta a punta con negocios reales, la pantalla «¿Cómo se vería tu marca?» revisada por UX y en un teléfono, memoria del render medida). |
| F11 | 10 · «Foto reducida» | **No se arregla** («No arreglarla», en contra de nuestra recomendación). *(razón de la opción que eligió, en contra de la recomendación)* Ese camino se reemplaza. m-25042572 no se construye. |
| — | 6 · Aprobadas y programadas | **No la respondió el fundador.** *(nuestro)* Nuestra lectura de la arquitectura firmada (§2.7): cada pieza fija su versión y su recorte, y nada se recompone solo; por eso las aprobadas o programadas no cambian. |

### Enmienda a F3 (2026-12-22)

**Lo que decidió el fundador.** A la pregunta «Si no hay una foto limpia de un producto, ¿se la
pedimos antes de proponer estilos?» respondió: «Sí, pedírsela». Es lo único que respondió ese día
sobre F3; el logo obligatorio viene de su respuesta del 2026-12-01.

**Cómo lo aplicamos.** Todo lo que sigue es *(nuestro)*, para cumplir esa respuesta:

- *(nuestro)* Las fotos de las redes **se usan solo si** el negocio tiene ahí una foto limpia y
  **propia** de un producto: publicada por su cuenta, sin texto encima, que no sea la portada de un
  video y de **1000 px o más por el lado corto**.
- *(nuestro)* Una foto **que el dueño sube** porque se la pedimos solo tiene que mostrar el producto con
  claridad; no se le exige haber estado publicada.
- *(nuestro)* Una foto **del catálogo** pasa la misma revisión que cualquier otra antes de que la
  ronda automática la use, para que una mala no gaste esa ronda.
- *(nuestro)* **Ninguna ronda pagada corre sin** una foto que pase la revisión.
- *(nuestro)* Mientras falta la foto, el negocio está en el caso de F4 «todavía no tiene propuestas»:
  no queda bloqueado, sigue con los 7 diseños y se le dice qué le falta.

**Por qué:** SISVIS-003 (`docs/modelos-generativos/pruebas.md#sisvis-003`) midió lo que F3 daba por
«sin probar». Con fotos de las redes, solo 2 de 12 propuestas fueron publicables según un juez, las dos
del único negocio con fotos así. El umbral de 1000 px sale de tres negocios: es un punto de partida.
**Falta:** reconocer por código el texto encima, y las caras de clientes o menores, no está medido.

Etiquetas: **[V]** medido o leído (código, producción, prueba con id) · **[F]** decisión del
fundador · **[H]** estimación nuestra. Una cifra calculada hereda la etiqueta más débil.

## 1. Contexto

### 1.1 Lo que hay en producción [V]

- Desde el 2026-11-17 la capa de imagen está encendida para todos los negocios
  (`QUALIFY_IMAGE_LAYER=on`): Seedream 5.0 pro hace la foto base, Claude escribe la capa
  (`piece_layers`, migración 0163) y Remotion compone con la plantilla **`layer_still`**
  (`layout_version` 3, `engine_revision` 4), uno de los 7 diseños cerrados del catálogo
  (`docs/catalogo-disenos-imagen-carrusel.md`). Todo según ADR 49.
- El recorte de las figuritas ya corre: Seedream 5.0 pro sobre un color plano + `kawaii.cut_out`
  (`qualify_creative/seasonal/kawaii.py`), tabla `product_sticker_characters` (0155), trabajo en
  `creative_jobs` por el `creative-worker` (ADR 41), precio `per_sticker_character` US$0,045 (desde
  `pricing_data/v9.json`).
- `main` está en la tabla de precios **v10** (`pricing_data/v10.json`, leída el 2026-12-01); la
  siguiente libre es **v11**. `claude-opus-5-5` y `claude-sonnet-5-5` están en la tabla;
  `claude-fable-5-2` no.

### 1.2 Lo que midió el spike [V]

| Prueba | Qué mostró (y nada más) |
|---|---|
| **SISVIS-001** | El sistema de Bianki pasado a datos se dibuja en Remotion casi igual píxel a píxel (horario y pagos idénticos; productos < 0,5 % de píxeles distintos; historia 0,7 %). Una llamada a Fable 5.2 con esquema libre: US$1,76, 423 s, 3 propuestas válidas para Polette. |
| **SISVIS-002** | Con el esquema restringido v1 (la IA elige, el equipo dibuja) las rondas salen 68–90 % más baratas y más rápidas. Opus 5.5 a esfuerzo `high`: ~3,5× menos costo que Fable (US$0,13–0,17 por ronda de 3, 48–68 s); calidad **parecida a ojo de un solo juez**, con una corrida por negocio y dos negocios: no hay una comparación de calidad medida. Opus perdió 1 propuesta en el render (bloque achicado a 0,82); Fable ninguna. Un negocio con logo + colores + un producto con precio y fotos de teléfono recibe propuestas publicables pero simples; uno con solo el nombre no recibe nada publicable. Lo que la prueba concluye, con dos negocios, es **al menos 1 producto con foto y precio**; que el logo también haga falta **no está en la evidencia [H]**. Nada de esto es decisión del fundador. `brand_still` tiene un pico de 327 MB bajo el límite de 1536m del render, 0,8–2,1 s por imagen. |
| **RECORTE-003** | Seedream 5.0 pro cambió el producto en 1 de 30 fotos reales. El verde pasó 10 de 10; el magenta 3 de 8 y nunca se probó con las combinaciones de botellas verdes. De ahí sale la regla de clave **propuesta [H], no medida como regla**: verde por defecto, magenta si el producto es verde saturado, nunca azul; la confirma la historia de sombras y clave. El recorte de sombras pintadas no está confirmado con fotos nuevas. Un solo juez. |

### 1.3 Decisiones del fundador que este ADR toma como dadas [F]

| Fecha | Decisión (de Herwin Rey) |
|---|---|
| 2026-11-17 | Cada marca tiene su **sistema visual** (S1). Las propuestas se generan **automáticamente** cuando «Tu marca» tiene los datos mínimos y se muestran sobre el contenido del propio dueño («¿Cómo se vería tu marca?»); el dueño elige una; **no en el Alta** (S2). Él dijo **cuatro** propuestas. El kit de inicio **es** el módulo «Plantillas» dentro de «Crear publicación» (S3). Volver a una versión anterior es **requisito duro** (S4). El sistema de Bianki se reutiliza **tal cual** (S5). |
| 2026-11-26 | Al menos una propuesta de la IA para Polette se puede publicar tal cual. Comentario de la clienta, reenviado por él: elegiría la primera (la morada), pero quiere que se regeneren más opciones antes de confirmar, para estar segura. *Que la favorita se quede a la vista mientras pide más es lectura nuestra, no decisión suya.* |
| 2026-11-30 | El recorte de producto usa **Seedream 5.0 pro por el camino de las figuritas** (fondo plano de clave + `cut_out`), con el **contorno de Claude** como respaldo. **Rechazado:** un modelo propio en el servidor y agrandar el servidor para esto («¿por qué vamos a implementar un modelo en nuestro server si tenemos un montón de modelos y herramientas para lograr esto?»). |
| 2026-12-01 | El dueño **aprueba cada recorte al lado de su foto original** antes de que se use. |

**Regla general que este ADR deriva del 2026-11-30:** *primero los modelos y herramientas que ya
tenemos contratados y conectados.* Un modelo propio en el servidor, un servidor más grande o un
proveedor nuevo solo se proponen después de mostrar, medido, que ninguna herramienta contratada
alcanza la vara, y siempre con tabla de opciones para el fundador.

**Reglas vigentes** (no son de este ADR): Remotion es el único compositor (sin Pillow, 2026-11-12);
una sola Postgres con RLS (ADR 31); nada de proveedor ni runtime nuevo sin tabla de opciones y su
decisión; procedencia; asistido, nunca autónomo; **regla del precio del 2026-11-14** (el precio va
como una línea de texto en la moneda del negocio, nunca pastilla ni botón). Su choque con el
banderín de precio de Bianki y su línea «REF» lo resolvió el fundador el 2026-12-01 (F1, F2): la
regla sigue para `layer_still` y un estilo de marca puede traer su propio componente de precio.

### 1.4 La revisión de arquitectura del 2026-11-26

El comentario del 2026-11-26 en la épica m-25042540 fijó la forma que este ADR formaliza: la
geometría de las recetas en una biblioteca del equipo versionada; la propuesta de la IA solo elige
tokens, variantes de componentes y una variante de receta; un estilo portado puede traer su
geometría; cinco tablas (versiones inmutables, rondas idempotentes, favoritas, puntero activo,
bitácora de activaciones); volver atrás = una activación nueva; la pieza fija su versión;
validación en Python y otra vez en el render; solo `asset://`; fuentes en lista cerrada y
empaquetadas; cobertura de glifos; contraste en cada par; un control de render antes de que el
dueño vea una propuesta; `brand_still` como plantilla nueva; la capa se bifurca solo si hay estilo
activo; Bianki se carga con un comando de administración.

## 2. Decisión (arquitectura)

**El estilo de una marca es un documento JSON validado que vive en Postgres como versiones
inmutables por marca, con RLS. Un puntero por marca dice cuál está activa y cada cambio de puntero
queda en una bitácora que solo crece; volver atrás es una activación nueva. Las propuestas de la
IA salen en rondas idempotentes en la cola de ADR 41, eligen solo dentro de una biblioteca de
recetas del equipo, y nadie ve una propuesta que no pasó el validador y el render. Una pieza
compuesta con estilo fija la versión con la que se compuso. La plantilla nueva `brand_still`
dibuja las piezas de las marcas con estilo activo; los negocios sin propuestas siguen en `layer_still`
sin cambios y los que tienen propuestas eligen su estilo antes de crear (F4).
El recorte del producto es una versión aprobada de cada foto de producto, no un paso de cada pieza.**

### 2.1 Modelo de datos: cinco tablas (más la de referencias de §2.4), todas con `tenant_id` + `brand_id` + RLS

Cada tabla lleva `tenant_id NOT NULL`, `ENABLE` + `FORCE ROW LEVEL SECURITY` y la política
`NULLIF(current_setting('app.tenant_id', true), '')::uuid` en la misma migración
(`qualify-migration`). El estilo es **de la marca** (`brand_id`), no del negocio: con ADR 43 un
login maneja varios negocios y cada uno tiene su estilo (ADR 24: `tenant_id` ≠ `brand_id`). Las
claves foráneas entre estas tablas son compuestas `(tenant_id, id)`, como en `creative_jobs`.

| Tabla | Qué guarda | Reglas |
|---|---|---|
| **`brand_style_versions`** | Una versión del estilo. Columnas: `id`, `tenant_id`, `brand_id`, `origin` (`ported` · `ai_proposal` · `adjustment`), `parent_version_id`, `round_id` (si es `ai_proposal`), `schema_version` (`v1` o `ported_v0`, §2.2), `library_version` (la biblioteca de recetas con la que se valida y compila; `NULL` en `ported_v0`), `name` (en español, para el dueño), `style_family`, `doc` (`jsonb`), `doc_sha256`, `font_families text[]` (los assets del documento van en `brand_style_asset_refs`, §2.4), `model_id`, `prompt_version`, `pipeline_version`, `validator_version`, `gate_report` (`jsonb`, lo que dijo el render, §2.3), `created_by`, `created_at` | **Inmutable:** el rol de la app no tiene `UPDATE` sobre la tabla y un disparador rechaza cualquier `UPDATE`. Cambiar = insertar una versión nueva con `parent_version_id`. Solo se inserta una versión que ya pasó el validador **y** el render (§2.3): no hay estado «pendiente» en una fila inmutable. `UNIQUE (tenant_id, brand_id, schema_version, library_version, doc_sha256)` (con `NULLS NOT DISTINCT` para `library_version`): el mismo documento contra la misma biblioteca no se guarda dos veces; la ronda inserta con `ON CONFLICT … DO NOTHING` y devuelve el id existente. Solo se borra en cascada con la marca. |
| **`brand_style_rounds`** | Una ronda de propuestas de la IA. `tenant_id`, `brand_id`, `request_key` (`UNIQUE (tenant_id, request_key)`), `trigger` (`auto_minimum_data` · `owner_more_options` · `admin`), `requested_n`, `status` (`pending` → `running` → `ready` · `failed`), `input_fingerprint` (hash de los datos de «Tu marca» que recibió el modelo), `model_id`, `prompt_version`, `pricing_table_version`, `quoted_usd`, `cost_usd`, `vendor_request_started_at`, `raw_response_key` (la respuesta cruda en R2, para volver a validar sin pagar), `valid_count`, `discarded` (`jsonb`: cada candidata descartada y por qué), `creation_charge_id` (nulo en la ronda automática y en las dos siguientes; desde la cuarta, la creación que consumió: F6) | Idempotente: un reintento con la misma `request_key` devuelve la ronda existente y nunca paga dos veces (`vendor_request_started_at` escrito **antes** de la llamada pagada, como en 0155). La ronda es un trabajo nuevo de `creative_jobs` (`kind = brand_style_round`), nunca en la ruta de la petición. |
| **`brand_style_favorites`** | `(tenant_id, brand_id, version_id)` como clave, `created_by`, `created_at` | Marcar y desmarcar insertan y borran filas; las favoritas **no** dependen de la ronda, así que pedir otra ronda no las toca. Soporta la lectura nuestra del 2026-11-26 sin decidirla: si el fundador no la confirma, la pantalla simplemente no las muestra. |
| **`brand_style_active`** | Una fila por marca: `(tenant_id, brand_id)` como clave, `version_id`, `activation_id`, `updated_at` | El único puntero. Se escribe solo junto con una fila de `brand_style_activations`, en la misma transacción, con la fila bloqueada (`SELECT … FOR UPDATE`). |
| **`brand_style_activations`** | Bitácora: `id`, `tenant_id`, `brand_id`, `version_id`, `previous_version_id`, `kind` (`choose` · `rollback` · `adjustment` · `admin_load`), `request_key` (`UNIQUE (tenant_id, request_key)`), `actor_user_id`, `created_at` | **Solo crece:** el rol de la app tiene `INSERT` y `SELECT`, nada más. **Volver atrás = una activación nueva** de `kind = rollback` que apunta a una versión vieja; nada se borra ni se edita (S4). La lista «Versiones anteriores» con «Usada desde el {fecha}» se lee de aquí. |

**Toda `request_key` es única por negocio:** `UNIQUE (tenant_id, request_key)` en cada tabla que
la tiene (rondas, activaciones, recortes), nunca global.

**Qué va en columnas y qué en el JSON.** En columnas va lo que se consulta, se une, se restringe
o se audita: identidad, marca, origen, padre, ronda, versiones de esquema, biblioteca, validador y
prompt, hash, familias tipográficas y procedencia; los assets, en su tabla de referencias. En `doc` va solo el diseño: colores por
rol, tipografía, fondo, formas, variantes de componentes, receta elegida por tipo de pieza y voz.
Ninguna regla de negocio lee el interior de `doc` desde SQL; si alguna vez hace falta, se
promueve a columna en una versión nueva del esquema.

**Volumen [H].** ~4 propuestas por ronda × ~3 rondas + ajustes ≈ 20 versiones por marca al año;
con 100 marcas ≈ 2.000 filas al año, de 10–20 KB de `jsonb` cada una ≈ 40 MB al año. Rondas,
favoritas y activaciones son menos. Nada de esto se acerca al umbral de ADR 31.

### 2.2 Esquema v1 y de quién es la geometría

- **La geometría es del equipo.** Las recetas (cajas en fracciones del lienzo, bloques, formatos)
  viven en una **biblioteca versionada en el repositorio**:
  `packages/creative/src/qualify_creative/brand_system/recipe_library.vN.json`, generada por
  `build_library.py`, igual que `effects_data/vN.json` en ADR 50. **Una versión de la biblioteca
  nunca se edita en su lugar**; un cambio es `vN+1`, y cada versión de estilo guarda la
  `library_version` con la que se validó.
- **Una propuesta de la IA solo elige** (esquema `v1`, `model_v1.py` del spike): colores por rol
  (el único lugar con hexadecimales), tipografías de la lista cerrada (§2.5), una variante de fondo
  con parámetros acotados, variantes de componentes, voz, frases cortas de etiqueta y cinta, y un
  id de variante de receta por tipo de pieza. **No escribe** nombre, precio, descripción, horario,
  dirección ni fotos: esos huecos se llenan desde los datos del negocio al componer.
- **Frases sin datos.** SISVIS-002 mostró que el modelo cuela datos en el texto libre (la ciudad, el
  nombre del negocio, un rubro supuesto). El validador rechaza una etiqueta o cinta que contenga el
  nombre del negocio, un producto o un lugar de sus datos; los hechos solo entran por huecos.
- **Un estilo portado puede traer su geometría** (`schema_version = ported_v0`): el documento
  completo del spike (recetas con sus cajas), como Bianki. Lo valida el mismo validador, salvo la
  regla de «receta de la biblioteca».
- **Compilación determinista.** `compile_to_v0` convierte un `v1` + la biblioteca fijada en el
  documento que dibuja el motor. Se compila al componer, no se guarda: la misma versión y la misma
  biblioteca dan siempre los mismos píxeles para el mismo `engine_revision`.

### 2.3 Validador y control de render

1. **Validador en Python** (`validator_version` en cada fila): esquema pydantic, rangos, listas
   cerradas, receta existente en la biblioteca y del formato correcto, **contraste en cada par
   texto/fondo que la receta realmente usa** (≥ 4,5:1 en texto pequeño, ≥ 3:1 en títulos, la vara
   de m-25042547; en un estilo portado a mano es un aviso, §2.9), **cobertura de glifos** (cada familia elegida cubre ñ, ¿, ¡, á, é, í, ó, ú, ü
   según `fonts.vN.json`) y solo referencias `asset://<id>` a assets de esa marca.
2. **Validación otra vez en el render.** `brand_still` valida sus props contra el esquema exportado
   y responde **422** con el motivo si algo no cuadra; un servicio de render nunca dibuja un estilo
   que Python no habría aceptado, aunque lo mande otro llamador.
3. **Control de render antes de que el dueño vea una propuesta.** Cada candidata se dibuja con el
   contenido real del dueño en cada muestra de «¿Cómo se vería tu marca?». Si el motor informa un
   precio retirado o un bloque de texto achicado por debajo del mínimo que fija la biblioteca, la
   candidata se descarta y se cuenta en `brand_style_rounds.discarded` (SISVIS-002 descartó una así,
   achicada a 0,82). Solo las que pasan se insertan como versiones. Costo [V+H]: US$0 de proveedor
   (Remotion propio); 4 propuestas × 3 muestras ≈ 12 imágenes × 0,8–2,1 s ≈ 10–25 s en el render de
   concurrencia 1.
   Desde la **biblioteca v2** (m-25382003) el control también mira la pieza **ya dibujada**, no las
   cajas declaradas: descarta un título o una etiqueta sobre el logo o el producto, un texto de
   menos de 30 px, una historia fuera de la zona segura (270–1536) y, donde el texto va sobre la foto
   a propósito, un contraste insuficiente o una foto tapada por el velo. Los topes viven en la
   biblioteca (`layout`) y las reglas de dibujo en el documento (`legibility`); **un estilo portado
   no lleva ninguna** y se dibuja igual que antes. Las propuestas nuevas usan `LIBRARY_VERSION`; la
   v1 sigue cargando para las versiones guardadas con ella.
   El **contorno** de un título (`outline_second`) solo se dibuja desde 120 px de letra ya achicada y
   con contraste 7:1 contra el peor tono del fondo; por debajo, la segunda línea se rellena con
   `second_color`. Es un solo umbral para el dibujo y para el control, fijado dibujando títulos de 70
   a 150 px con contrastes de 3 a 11 y mirándolos en ancho de teléfono. El validador pide 4,5 a ese
   color. También se rellena, con cualquier tamaño, la letra hecha de piezas encimadas (las variables,
   como Unbounded o Fredoka): su contorno deja rayas dentro.
   **Ningún texto toca a otro:** el dibujo separa etiqueta, líneas del título, franja, precio y nota
   por su tinta real, con tildes, eñes y rabos («Ñoquis» no puede leerse «Noquis»), y el control mide
   cada texto contra todos los demás y rechaza cualquier cruce. Un destello que toque un texto o el
   logo no se dibuja. Tampoco se corta: la muesca de un banderín no llega a la letra, y el control
   rechaza cualquier letra fuera de su banderín, de su sello o de la pieza.
   **El producto recortado se ve entero:** se coloca por su silueta, lo más grande posible dentro de
   la ventana visible y sin quedar debajo del sello. Una foto sin recorte sigue llenando la ventana
   en la v2; desde la v3 también se ve entera (abajo).
   **Lo que no cabe se sabe antes de pagar:** cada receta de producto declara el precio y el sello
   más largos que dibuja enteros con cualquier letra de la lista (`max_chars`, `max_ref_chars`). El
   precio más largo del catálogo («9.999.999.999,99») cabe en `center` y `title_top`; `side` llega a
   nueve caracteres («1.250.000»), y el sello a 6 y 10. El título, la etiqueta, el horario, la
   nota y el usuario de la red se miden con las letras del propio estilo. Un estilo sin tamaños
   mínimos (biblioteca v1 o portado) solo mide el ancho de cada línea de su título, al 40 % de su
   tamaño: ni el alto del bloque ni un archivo de letra propio (m-25192166).
   Ante la duda deja pasar: rechazar un título que sí se dibuja bien es peor que cobrar uno que no. `content_fit.content_problems` lo
   responde sin dibujar y `fitting_recipes` dice qué recetas sí toman el contenido o, si ninguna,
   cuántos caracteres caben. **No mide** la descripción (la escribe el modelo) ni la dirección: esas
   solo las juzga el control sobre la pieza dibujada. **Tienen que consultarlo antes de cualquier
   llamada pagada: m-25042550, m-25042555 y m-25192166**. La generación ya lo hace (§2.7, paso 2) y
   las rondas de propuestas (m-25042555) también, antes de pagar la revisión con Haiku y de dibujar.

   **Biblioteca v3** (m-25382506). Las propuestas nuevas se escriben con ella; las guardadas con la v1
   o la v2 se siguen dibujando igual y no ganan piezas.
   - **Acompañantes** (`companions`): los formatos que nadie elige y que cada estilo recibe al
     compilarse, de la misma familia que las recetas que eligió. De `product_hero` salen el producto
     en 1:1 (`product_square`), la historia de producto con precio (`product_story`) y la idea sin
     producto ni foto en 4:5 y 1:1 (`idea`, `idea_square`); de `story`, la idea con foto
     (`idea_photo`, `idea_photo_square`). Todas las de producto admiten el precio más largo, porque
     no hay otra receta de ese formato a la que ir. La propuesta de la IA no cambia: elige lo mismo.
   - **La foto con su fondo se ve entera** (`legibility.whole_photo`): el marco toma la forma de la
     foto, dentro de la imagen. Antes un círculo cortaba un frasco alto o una silla.
   - **Un título largo ocupa hasta cuatro líneas antes de achicarse** (`title_lines`) y nunca se
     dibuja a menos de 44 px sobre el lienzo de 1080 (`min_title_px`). `content_fit` suma lo que
     ocupa el bloque entero y rechaza antes de pagar el nombre que pediría una letra menor.
   - **Un precio corto se ve grande** (`grow_to`): crece mientras deje aire a los textos de su bloque;
     uno largo queda del tamaño de siempre.
   - **La foto ocupa el sitio de lo que falta**: sin precio (`no_price_box`), sin descripción
     (`no_text_box`) o sin ninguno de los dos (`alone_box`). En 4:5 una foto 3:4 llega a la
     mitad del ancho (45 % en `side`); en 1:1 la altura no da para tanto: del 31 % al 50 %.
   - **La sombra del título sigue el tamaño de la letra** (`clean_title_shadow`), y una letra tan
     oscura como su sombra no la lleva: se leía como una mancha.
   - **Una foto más alta que su marco conserva la parte de arriba** (`focus` a un 20 %), donde está la
     cabeza de una persona, un animal o un producto de pie. Es una regla fija: no reconoce qué hay
     en la foto.
   - **La etiqueta de producto se escribe para cada pieza** (`product.kicker`) o no está; antes era la
     misma del estilo en todas. `tone.tags` queda sin uso en las recetas de producto.
   - **La etiqueta solo va en la pieza que muestra un producto por su nombre** (m-25042555). Las ideas, los
     consejos y las historias con foto no tienen sitio para ella, en ningún formato: «Tu almuerzo para
     llevar» sobre «Un consejo para tu casa» confunde. Ese espacio es del título y del texto. La cinta sigue,
     porque describe el negocio.
   - **En una historia, las palabras van arriba y la foto baja hasta el final** (las tres de `story` y
     las tres de `product_story`). Con el texto debajo de la foto, el color tapaba la mitad del
     producto y quedaban unos 400 px vacíos, porque bajo 1536 no puede ir texto; el medio círculo
     del pie parecía un hueco donde faltaba algo y ya no se dibuja en ninguna.
   - **Cada hueco de una idea pide algo distinto.** `slots.py` dice qué escribir en cada uno
     (`Slot.about`) y para qué es la receta (`RecipeSlots.about`): el título no anuncia una lista que
     el texto no trae, el texto no repite el título, y una razón, un ejemplo o un uso solo se
     escriben si están en los datos.
   - **La descripción y la moneda tienen un tamaño mínimo al leerlas** (`min_body_px` 38 y
     `min_code_px` 34, m-25042555), sea cual sea la letra: una condensada se dibuja más grande hasta que
     se lee como una normal. El control rechaza la pieza que quede por debajo.
   - **Las cifras de un precio nunca se tocan** (`digit_air`): el espacio entre ellas se abre lo que
     pida cada letra. Con Fredoka se pegaban.
   - **La descripción sube hasta el título en la historia de producto** (`rise`) y **la foto crece hasta
     ocupar lo que sus textos dejan libre** (`fill`), salvo cuando la pieza lleva sello. Los textos
     que van debajo de ella bajan hasta la cinta o, si el estilo no tiene, hasta el pie, y la foto gana ese alto.
   - **El fondo no ensucia los textos:** no se dibuja la luz del centro cuando se vería como una mancha
     (`clean_ground`), ni los puntos detrás de un texto (`quiet_dots`).
   - **Las tres historias tienen sitio para el consejo del dueño, entero** (`story.text`, hasta 120
     caracteres, m-25042550). La caja que le hace sitio (`no_price_box`) solo se usa cuando hay consejo:
     una historia sin él no reserva ese lugar. La última línea queda siempre a 44 px o más de la cinta.
   - Estas últimas reglas cambiaron la v3 **antes de su primer uso**: el interruptor estaba apagado y
     ningún estilo se había guardado con ella. Desde el primero que se guarde, no se toca.
   - Una pieza de producto solo recibe recetas que muestran el producto, y ninguna receta de dos
     productos se ofrece con la misma foto dos veces.

### 2.4 Assets: solo `asset://`, nunca URLs externas

Logo, tramas propias, fotos, recortes y fuentes propias de una marca se referencian como
`asset://<id>` y resuelven a objetos de R2 de esa marca (`ObjectGate`), como manda
`packages/render/CONTRACT.md`. Una URL externa en el documento es un error del validador.

**Candado: tabla de referencias, no una columna.** Un `uuid[]` no puede llevar FK, así que no
impide nada. En su lugar, `brand_style_asset_refs` (RLS): `tenant_id`, `brand_id`,
`style_version_id`, y exactamente uno de `business_media_id` → `business_media` o
`product_media_id` → `product_media`, ambos `ON DELETE RESTRICT` con FK compuesta
`(tenant_id, id)`, y `UNIQUE (tenant_id, style_version_id, business_media_id, product_media_id)`.
Es el mismo molde que `piece_media_refs` (ADR 49 §2.6) y se suma a sus dos capas: el disparador
`BEFORE UPDATE OF deleted_at` que rechaza la lápida de un medio también mira esta tabla, y la FK
`RESTRICT` queda como última línea. Las fuentes propias de una marca, que no son medios de la
Galería, se referencian igual con su propia FK a la tabla donde se guarden.

**Regla de liberación**, para que una versión inmutable no bloquee un asset para siempre: una
versión **referencia** sus assets mientras esté **activa, favorita o fijada por una pieza** que
existe (`piece_layers.style_version_id`). Cuando deja de estar en los tres casos, el conciliador
diario borra sus filas de `brand_style_asset_refs` (borrar referencias no toca la versión, que
sigue inmutable) y el medio queda libre para «Quitar». Activar una versión, o marcarla favorita,
vuelve a crear sus referencias en la misma transacción; si el dueño ya quitó un medio que la
versión usa, la activación se rechaza con un aviso, nunca dibuja un hueco vacío. El render además
comprueba que cada `asset://` existe antes de validar.

*(Enmienda m-25192165, firmada por el fundador el 2026-12-21)* Sin conciliador: el candado se lee
al preguntar. En vez de `RESTRICT`, manda el disparador de borrado (FK a los medios en `CASCADE`).

*(Adenda m-25192166, 2026-12-22, nuestra)* La migración 0208 suma el tercer caso a
`brand_style_version_holds_media`: la versión que fijó una pieza. «Que existe» se lee como «que
todavía necesita sus archivos» (`piece_holds_media`, la misma regla de la foto y del recorte de la
pieza): un borrador, una aprobada o una programada siempre; una publicada, 30 días; una descartada,
nunca. Una pieza no se borra nunca, así que leerlo al pie de la letra dejaría la foto bloqueada
para siempre.

### 2.5 Fuentes: lista cerrada, empaquetadas en la imagen de render

- La lista vive en `fonts.vN.json` (versionada, como la biblioteca). Solo entran familias con
  licencia libre para uso comercial (OFL o Apache) que cubran los glifos del español.
- **Los archivos se empaquetan en la imagen de render** (woff2, subconjunto latino). El render no
  baja fuentes de la red al componer: SISVIS-002 las bajó de Google por red y eso no se lleva a
  producción (dependencia externa en cada imagen y píxeles que cambian si cambia el archivo
  servido).
- Las fuentes propias de una marca (los woff2 de Bianki) entran solo como asset de esa marca,
  cargadas por el comando de administración (§2.9) después de la comprobación de glifos.
- Costo [H]: unos pocos MB más en la imagen de render. Avisar en el PR del render: en el spike
  `npx remotion bundle` se quedó sin heap de Node en Docker Desktop (spike §7.5); si pasa en CI,
  la salida es `NODE_OPTIONS=--max-old-space-size=4096` solo en ese paso.

### 2.6 `layer_still` y `brand_still`: regla de selección y convivencia con producción

- **`brand_still` es una plantilla nueva**, con su propio `engine_revision`, que forma parte del
  `jobId` y de la clave del objeto como en ADR 49 §2.2. `layer_still` **no se toca**: su
  `engine_revision` 4 y sus 7 diseños siguen igual.
- **La capa se bifurca en un solo punto** de `creative/image_pipeline/`: si la marca tiene **estilo
  activo** y el tipo de pieza tiene receta en esa versión, la capa recibe las recetas de esa
  versión y Claude elige la receta y llena sus huecos sobre un esquema cerrado (m-25042550), y la
  composición va a `brand_still`. **Si no, `layer_still` exactamente como hoy.** La cola, el
  reintento de 10 minutos, la revisión de lo compuesto, el registro de costo y la regla B5 (una
  pieza con precio nunca se publica sin él) valen igual en los dos caminos.
- `QUALIFY_IMAGE_LAYER` sigue siendo el interruptor de la capa. Un interruptor nuevo,
  `QUALIFY_BRAND_STYLE` (`off` · lista de negocios solo para pruebas · `on`), deja apagar `brand_still` si algo falla. Es una variable de
  entorno, no un servicio nuevo. **Se enciende para todos los negocios a la vez** (F10).
- **Sin estilo provisional (F4):** un negocio con propuestas no crea su primera imagen, carrusel,
  historia o plantilla hasta elegir un estilo. Un negocio que todavía no tiene propuestas (sin logo)
  sigue en `layer_still` con los 7 diseños y se le dice qué le falta *(nuestro, no objetado)*.
- Nada se recompone en masa al encender: las piezas ya compuestas se quedan como están.
- Carrusel: un trabajo de `brand_still` por diapositiva, como `layer_still` (ADR 49 §2.2).
- **Cómo elige la receta** *(nuestro, m-25042550; conectado en el paso 2 de m-25192166, apagado)*: el servidor descarta
  antes las recetas de otro formato, sin la foto o el dato que necesitan, o que no imprimen el precio
  de una pieza que lo tiene; si no queda ninguna, va a `layer_still` sin llamar al modelo. Claude solo
  puede escribir etiqueta, título de dos líneas, texto, sello y cinta. Cada afirmación tiene que estar en
  lo que el dueño guardó o escribió, nunca en el tema que propuso Claude: primero la revisan reglas sin costo
  y después Haiku 5.5, que solo ve los textos y lista lo que afirman; el código busca cada afirmación en los
  datos. Un texto que falla se corrige una vez; después se quita si es opcional, y si es el título se
  pone uno seguro (el nombre del producto o el título fijo de la receta). Sin título seguro, sin receta, con
  un error de la API al escribir o con un estilo que no se puede leer, la pieza va a `layer_still`. Si lo que
  falla es la revisión, solo se dibuja lo que pone el servidor. Por ahora escribe una imagen por llamada:
  los carruseles siguen en `layer_still`.

### 2.7 La pieza fija su versión

`piece_layers` gana `style_version_id` (nulo = `layer_still`; FK compuesta a
`brand_style_versions`), `recipe_variant_id`, `recipe_library_version` y **`cutout_id`** (nulo =
la foto en el disco; FK compuesta `(tenant_id, cutout_id)` → `product_media_cutouts`
`ON DELETE RESTRICT`). La procedencia de la composición ya guarda la plantilla y su
`engine_revision`. **Recomponer una pieza** (editar un texto, la revisión de lo compuesto, un
reintento) **usa la versión y el recorte fijados, nunca los activos ni «el aprobado de ahora»**:
el producto de una pieza no puede cambiar ni volver al disco sin que nadie lo pida.
Por eso las piezas aprobadas o programadas **no cambian** cuando el dueño cambia o vuelve de
estilo. *(nuestro)* Es nuestra lectura de la arquitectura firmada para la pregunta 6; el fundador
no la respondió aparte.

#### Adenda (2026-12-22, m-25192166, paso 1 de 3): cómo queda guardado

Construido con el interruptor apagado: todavía nada dibuja con un estilo.

- **Columnas (migración 0208).** `style_version_id`, con FK por negocio **y marca**;
  `recipe_variant_id`, la variante de la biblioteca (`product_hero.side`) o el nombre de la receta
  en un estilo `ported_v0`; `recipe_library_version`, nula en `ported_v0`, que no tiene biblioteca.
  `cutout_id` ya existía (0205). `layout_id` guarda el nombre de la receta (`product_hero`): su
  regla no admite puntos.
- **Reglas de la base:** hay receta si y solo si hay estilo; biblioteca y recorte, solo con estilo.
- **Una pieza con estilo nunca se guarda sin él.** Si falta, no es de la marca o su biblioteca no es
  la de la versión, `record_layers` falla y no se guarda nada de la pieza. En una de `layer_still`
  sigue como antes: se guarda sin su capa.
- **Una capa derivada copia** la versión, la biblioteca y el recorte de la que edita; si trae otros,
  se rechaza. Solo la receta puede cambiar.
- **Leer la versión fijada:** `brand_style.style_version`, esté o no en uso.
- **Aprobar:** `brand_still` cuenta igual que `layer_still` (`COMPOSERS`): si la imagen cambió
  después de verla, no se aprueba. Lo que se publica es el archivo aprobado, sin volver a dibujarlo
  (test).
- **Editar sus textos** se rechazaba en este paso, en vez de rehacer la imagen con `layer_still`; el
  paso 3 lo construye.

#### Adenda (2026-12-22, m-25192166, paso 2 de 3): una imagen nueva sale con el estilo

Construido con `QUALIFY_BRAND_STYLE` apagado. **No se enciende con clientes reales hasta que la
elección de receta y sus textos pasen su evaluación pagada** (`just eval-capa-estilo`,
m-25042550) **y el revisor de textos pase su prueba ciega** (`style_check`, con textos que Haiku no ha
leído): lo dice también el código donde se conecta. Apagado, la pieza es la de siempre, byte por byte
(test), y la primera pasada no consulta nada; una repetida lee un paso de la cola, por si el estilo
ya gastó en ella antes de apagarse. Todo lo que sigue es *(nuestro)*.

- **Qué piezas:** la «Imagen» y «Usar mi foto», una sola imagen. Carruseles y Reels siguen sin
  estilo. La biblioteca no tiene receta de 1:1: esa imagen sale como hoy.
- **Se decide una vez, antes de pagar la foto,** y queda guardado como un paso de la cola: si el
  dueño cambia de estilo mientras la pieza se hace, la pieza no cambia a mitad de camino. «Pedir otra
  versión» conserva el estilo de la pieza que se ve; si esa salió sin estilo por un fallo, lo vuelve a
  intentar.
- **Orden:** receta que toma el formato, el precio y los datos (`offers`, `fitting`) →
  archivos del estilo, logo y recorte → foto → Claude → `content_problems` otra vez → `brand_still`
  → control de render con los límites de la biblioteca de esa versión. Un texto que no cabe, o un
  dibujo rechazado por un texto, se escribe una vez más. A Claude solo se le ofrecen las recetas donde
  caben el precio y los datos.
- **Un reintento usa los datos de ahora.** La cola guarda los textos, no la pieza. El precio, el
  horario o el teléfono nuevos se dibujan y se vuelve a comprobar que quepan; un precio retirado no
  sale. Si un texto dice algo de un dato que cambió, o cambiaron el nombre, la descripción, el rubro o
  lo que escribió el dueño, se escribe otra vez con el mismo tope. La imagen y su procedencia salen
  siempre de la misma lectura.
- **Si algo falla en una pieza nueva, sale la pieza de hoy** sobre la misma foto, sin volver a cobrarla. El motivo queda
  en `image_assets.params.brand_style_fallback` (`code`, `detail`, `style_version_id`), para que una
  pantalla pueda decir «Esta publicación salió sin el estilo de tu marca». `code`: `no_recipe`,
  `name_too_long`, `name_has_symbol`, `name_has_link`, `name_not_a_title`, `does_not_fit`,
  `warning_left_out`, `nothing_to_tell`, `name_and_warning`, `file_missing`, `style_unreadable`, `texts_refused`, `drawing_refused`,
  `render_failed`, `failed` o `switched_off` (adenda del paso 3). Dos casos no son del estilo: con el
  servicio de render caído la pieza espera como hoy, y si el archivo no se puede guardar, falla como hoy. Una pieza que ya cayó a la de
  hoy no vuelve al estilo en otra pasada.
- **Si el dueño pide otra versión de una pieza que tiene el estilo y el estilo falla, la que ve se
  queda** y se le devuelve la creación: nunca la reemplaza la pieza de hoy. El dueño lee que esa vez no se pudo usar el estilo o, cuando volver a intentarlo terminaría igual, por qué (no hay un diseño,
  la advertencia no cabe, no hay nada para contar o falta un archivo); el código queda en
  `piece_versions.failure_reason` (`brand_style:…`) de la versión que no salió, con su gasto. Una pieza
  que no tenía el estilo sigue con la de hoy.
- **Dinero:** el estilo gasta como máximo US$0,12 dentro de los US$0,25 de la capa, y lo que gastó se
  le descuenta a la capa de hoy si toma el relevo. Lo gastado en una pasada anterior se lee antes de
  que algo pueda fallar o el interruptor se apague, y se registra una vez en cualquier salida. Una
  pasada repetida de la cola no paga nada dos veces (test).
- **Al guardar,** `record_layers` comprueba que sigan ahí las fotos de la versión. Si el dueño quitó
  una mientras tanto, la pieza falla y su gasto se registra igual. Con una pieza anterior a la vista,
  esa se conserva.
- **Logo:** una imagen nueva lleva el logo de hoy de la marca, puesto por la receta, también si el
  pedido lo quería dentro de la escena.
- **Recorte:** se dibuja el aprobado si la pieza lleva una sola foto de producto y no usa el lugar del
  dueño; «Usar mi foto» solo acepta el contorno de la foto real. La escena se genera igual: dejar de
  pagarla cuando no se ve es una decisión del fundador.
- **Volver a dibujar** da los mismos píxeles solo con el mismo `engine_revision`; por eso lo que se
  publica es el archivo aprobado.

#### Adenda (2026-12-22, m-25192166, paso 3 de 3): cambiar sus textos y qué lee el dueño

Con `QUALIFY_BRAND_STYLE` todavía apagado; las dos condiciones del paso 2 para encender siguen. Todo
lo que sigue es *(nuestro)*.

- **«Cambiar textos» usa lo fijado en la pieza:** versión, biblioteca, receta, recorte, y la foto y el
  logo por su huella (`files` de la capa). Nunca lo activo ni «el logo de hoy»: solo una imagen nueva
  lleva el logo de hoy. Funciona con el interruptor apagado y después de cambiar de estilo.
- **Campos:** los de la receta, cada uno con su límite. El de cada línea del título es lo que cabe con
  la letra del estilo (`content_fit`), no la estimación con que escribe la IA. Lo que se pasa queda
  escrito entero, con el aviso al lado del campo: nada se corta en silencio. El precio, el horario, el teléfono, la
  dirección y las formas de pago son datos del negocio y no se escriben ahí; se imprimen los que la
  pieza ya llevaba.
- **Antes de dibujar:** las reglas de texto de la receta, que quepa y el revisor de textos
  (`style_check`). Un rechazo dice qué texto y por qué, y la publicación queda como estaba. Si el
  revisor no responde, no se cambia nada: nunca se dibuja un texto sin revisar.
- **Las reglas del redactor que también valen aquí:** no hay imagen sin título, y el nombre de un
  producto va completo o no va («Cadena de oro» esconde que es laminada). Las dos, y que el título
  quepa, se miran antes de pagar. Si varios productos comparten el precio, la descripción de uno no
  prueba nada. Cada intento del dueño es una sola llamada: si falla, solo él la repite. Sin llave del
  revisor no se reserva ninguna revisión del día.
- **Costo para el dueño:** 0 creaciones y ninguna imagen generada. El revisor sí
  gasta: como máximo US$0,01 por cambio (unos US$0,001 por llamada [H]), registrado como el resto de
  las llamadas a Claude, con la publicación a la que pertenece (`metadata.draft_id`).
- **Lo ya revisado no se paga otra vez.** Lo que el revisor leyó en cada texto queda junto a la imagen
  (`image_assets.params.text_checks`, los 40 textos más nuevos) y el código lo juzga de nuevo, gratis,
  con los datos de hoy: así pasa la frase que el dueño acaba de agregar a su producto. Dos toques a la
  vez pagan una revisión.
- **Tope diario, contra repeticiones sin fin** (coordinación, 2026-12-22): 20 revisiones pagadas por
  publicación y 60 por negocio, en el día del negocio (`tenants.timezone`). Se cuentan en
  `consumption_ledger`, función `revision-de-texto`: la fila se reserva antes de llamar, así que
  también cuentan la revisión en curso y la que nadie respondió. Borrar un texto o repetir uno ya
  revisado sigue funcionando en el tope (`style_checked_texts.py`).
- **Más estricto que `layer_still`:** una afirmación cierta del dueño que no está en los datos de su
  negocio se rechaza y se le dice dónde agregarla.
- **Las frases del dueño que el programa copió son suyas** (m-25042550). Cambiar otro texto las deja
  enteras, sin etiquetarlas ni pagarlas otra vez. Las palabras que la marca prohíbe se buscan solo en
  el texto que cambia: una frase suya ya impresa no frena otro cambio.
- **Las etiquetas de esas frases van dentro del tope de la pieza** (US$0,12): viajan en las dos
  llamadas que la pieza ya hacía, y lo que cuestan sale del mismo medidor (test).
- **El nombre del producto dice qué tiene:** es muy largo, lleva un símbolo, lleva algo que parece una
  dirección web, o no sirve como título («Envío gratis»). Ninguno se cuenta como falta de diseño.
- **Dos motivos que son de las palabras del dueño:** la advertencia no cabe entera en ninguna receta
  (`warning_left_out`), o nada de lo que escribió es para un cliente (`nothing_to_tell`). Cada uno tiene
  su aviso y, como otra versión terminaría igual, ninguno invita a intentarlo de nuevo. Si los modelos no
  pudieron etiquetar sus frases, sí se invita. Aparte, si el nombre del producto habla de lo mismo
  que su advertencia y no caben juntos (`name_and_warning`), se pide acortarla o cambiar el nombre.
  El aviso de la advertencia pide revisar la publicación: el diseño de siempre no comprueba que la
  lleve.
- **Sin la advertencia entera, ningún texto lo juzga un modelo** (m-25042550, 2026-12-23). En el examen
  pagado, el revisor llamó «invitación» a 9 de 12 afirmaciones junto a un producto con advertencia, y 6
  se habrían impreso («Regálaselo a tu bebé»). Si la pieza no lleva enteras las advertencias del
  producto y del dueño, solo puede decir el nombre del producto, su precio, frases del dueño enteras y
  una lista cerrada en el código: con WhatsApp conectado, «Consultas por WhatsApp» (sirve para tú, vos
  y usted), «Escríbenos por WhatsApp» y «Pregúntanos por WhatsApp»; siempre, «Escríbenos» y
  «Pregúntanos». Vale para **todo** texto dibujado: título, cuerpo, etiqueta, sello, cinta y las palabras
  que el diseño pone solo («Para tu casa», `spec.no_fixed_texts`). Una frase del dueño que afirma algo del
  producto («Apta para piel sensible») tampoco se queda. Si en el lugar de lo que sale cabe la
  advertencia, va ella. No se paga otro intento: si el título no sirve va el nombre del producto y, si
  tampoco puede ir («Torta de maní» sin «Contiene maní»), la pieza sale con el diseño de siempre y su
  aviso (`warning_left_out` o `name_and_warning`). Se mira de nuevo al
  dibujar, por si la advertencia no cupo o los textos ya estaban guardados (`_beside_no_warning`). Lo
  que el dueño cambia a mano en su pieza sigue siendo suyo. Si la que falta es la del producto y la pieza
  conserva el estilo, el aviso de lo que quedó por fuera la cita y dice si por ella salieron otras
  frases (`layer_left_out`, entradas con `product`); se va cuando la imagen o el texto de la
  publicación la dicen entera, o al publicar.
- **Un salto de línea del dueño** (m-25042550; `style_line_breaks`, una sola función para ideas y
  descripciones) **se imprime « · »**: «una linterna⏎repelente» es «una linterna · repelente». Las cosas
  quedan aparte y ningún «no» alcanza a la siguiente, sea cual sea la palabra: «Escaso gluten · Leche
  entera». **El programa nunca pone una coma suya**: con ella, «Cero gluten⏎Leche entera, huevo y maní»
  diría que tampoco hay leche. Solo va un espacio tras una palabra que no cierra una frase («de», «para»,
  «el»…) si el renglón siguiente empieza en minúscula («hasta la una⏎Almuerzos» lleva el punto), o un
  signo del dueño, y al final no cuelga nada. Un renglón que solo separa («-», «•») no se imprime. Una etiqueta `<br>`, «|», una tabulación y dos o
  más espacios entre palabras cuentan como salto.
  **Segunda defensa, no la primera:** si en un **bloque** (las líneas sin `. ! ? : ;` entre ellas) hay un
  salto y una palabra que niega o limita («no», «sin», «solo», «cero», «0 %», «contraindicado»,
  «agotado», «cerrado», «excluye», «carece», «free», ❌, ×…), no se imprime ni así: «Gluten no⏎contiene
  leche». Es una sola frase para los modelos, no prueba nada y el aviso la cita con sus saltos. Si es una
  advertencia, vale la regla de la que nadie puede imprimir (abajo); si es lo único que escribió el
  dueño, sale el diseño de siempre (`sentence_in_lines`) con la frase citada, y si toda la idea es así
  no se paga ninguna llamada. De un encargo («Haz algo alegre⏎no pongas precios») el aviso no pide ponerlo
  en la imagen. Un título que niega («No contiene:») alcanza a lo de abajo: solo se une si todo son ítems
  de una lista.
  **El punto es solo del salto:** `says_whole` no lo da por igual a una coma, un espacio o un punto del
  dueño, ni al revés. **Los modelos no lo mueven ni unen frases con él:** un texto con « · » que no sea
  una copia entera se rechaza (`_Rules._dots`). Al dibujar, ninguna línea empieza con el punto
  (`brand_still`, `engine_revision` 5), y todas las letras del catálogo lo tienen; con una letra propia
  que no lo tenga lo dibuja otra fuente, sin cuadro.
- **Una advertencia que nadie puede imprimir no le quita el estilo a la pieza** (m-25042550,
  `Group.unplaced`): la que el dueño escribió en la misma frase que la escena («Una mesa con galletas
  con trazas de nuez», cuando un modelo ve una escena y el otro una advertencia, o por partes) o en
  varios renglones. El diseño de siempre tampoco la garantiza. La frase no se imprime y su aviso va
  primero. **Mientras solo esté en el aviso, a su lado va únicamente una lista cerrada**
  (`_Rules.claiming`, la misma función que cuando falta la advertencia del producto): el nombre del
  producto, el precio, los datos del negocio, el tema de la escena, las invitaciones de `NEUTRAL` y las
  otras advertencias del dueño que sí se pueden imprimir. Ninguna lista de palabras sabe que «Endulza el
  tetero» es un riesgo junto a una miel que no es para bebés. Las demás frases que escribió para la pieza
  quedan fuera, contadas y citadas en los avisos. Las de la descripción del producto también quedan
  fuera, sin citarlas ni contarlas: lo dice «Por eso quitamos otras frases.». Con una advertencia que
  escribió para la pieza, eso solo sale si quedó fuera otra frase suya, no un texto nuestro. Vuelven cuando escribe la
  advertencia de forma que quepa en la imagen; que ya esté en el texto de la publicación no cambia la
  imagen. Con producto, el título es siempre su nombre, nunca el tema: «Un bebé con miel» no puede ser el
  de una miel que no es para bebés. Sin producto ni tema de la escena no hay título: sale el diseño de siempre, sin pagar otro
  turno (`warning_in_scene`, `sentence_in_lines`), igual que si falta una etiqueta. **La primera llamada sí se paga** cuando la frase está mezclada: ella trae las etiquetas. Una
  advertencia sola que un modelo leyó como encargo o privada sigue como antes.
- **Una advertencia que la imagen no dice está en el aviso, salga la pieza por donde salga**
  (m-25042550, `style_missed.missed_params`). Un solo lugar lo decide, ya dibujada la imagen de siempre
  y sea cual sea el motivo: sin receta, nombre, precio o archivo, estilo ilegible, textos rechazados,
  error o demora de un modelo, dibujo rechazado, falla del servicio o estilo apagado a mitad de camino.
  Compara las advertencias escritas para la pieza y las del producto con los textos que sí se
  dibujaron. Con las etiquetas de los dos modelos, cita las advertencias. Si la pieza salió antes de
  leerlas, nadie sabe cuáles lo son: cita las frases y pregunta («Si alguna es una advertencia…»). Si no se sabe
  cuál de varios productos es, no cita ninguna descripción: dice que puede haber una. Avisa
  de más, a propósito. Mientras falte una, el motivo no dice «Puedes usarla así». El aviso se va cuando
  la imagen o la publicación la dicen; una negación antes o después, o una pregunta, no cuenta como
  dicha («¿Contienen maní? No»). **Después de las advertencias cita, contadas, las demás frases para el
  cliente que la imagen no dice** («…, y los lunes la segunda copa va por la casa»); nunca una escena, un
  encargo ni una nota privada, si ninguna etiqueta dice que un cliente la puede leer. **Si un modelo leyó una
  advertencia y el otro algo privado o un encargo** («Ojo, todavía nos deben el pedido de filtros»), el
  aviso no manda a publicarla: «Si es una advertencia para tus clientes, agrégala…; si no, déjalo así».
  Si los dos leyeron la advertencia y otra parte de la frase es privada («Contiene maní, el proveedor nos lo
  cambió»), el aviso es firme y cita solo la advertencia (`Group.quotes`); si no se puede separar, va el
  condicional.
  **Si los dos modelos coinciden en una parte de la frase y no en el resto** («Una mesa…, y los lunes la
  segunda copa va por la casa», donde solo uno llama escena a la mesa) y la imagen dice esa parte, el aviso cita la frase
  entera y además lo que la imagen dice: «Escribiste: «…». De eso, la imagen solo dice: «…». Si el resto es para tus
  clientes, agrégalo…» (`Group.apart`, `not_told`). Se va con el resto o con la frase entera en la publicación. Una frase que
  niega o limita no se parte así. Si los dos coinciden también en la escena y la imagen dice el dato, no hay aviso:
  la regla 48 del examen lo pide y aquí se incumple a propósito, porque al dueño no le falta nada. Cuando un aviso cita algo suyo, el
  motivo ya no dice que «no encontramos nada»: «no supimos qué parte de lo que escribiste es para tus clientes».
  Para lo que sí sale en la pieza sigue contando como advertencia (`Group.perhaps`). Cuesta una lectura de la descripción solo en esas piezas; una sin
  estilo activo, o con el interruptor apagado desde el principio, no cambia.
- **Si con el estilo no queda nada de lo que el dueño escribió para sus clientes, sale el diseño de siempre**
  (`fact_in_scene`, m-25042550; 2026-12-23). Pasa cuando su frase mezcla la escena y el dato y no se puede
  separar sin riesgo («Una torta, solo hoy»). Solo si los dos modelos coinciden en cada parte, o el marcador del
  punto siguiente encontró un mensaje que no se puede imprimir solo (también en una frase sin comas), si no hay otra
  frase para el cliente que sí se pueda imprimir, y si la pieza no es de un producto ni muestra datos del
  negocio. Se decide con la primera respuesta, sin pedir los textos otra vez. Una instrucción para
  nosotros («no digas que…») llega al diseño de siempre, como siempre. Mientras ni la imagen ni el texto de la
  publicación digan ese dato entero, el motivo lo dice y otro aviso cita la frase. La creación se cobra
  una vez, antes de hacer la pieza, y este cambio de diseño no la toca; lo que ya costó sigue en el mismo
  medidor. No cambió lo que se le pide a ningún modelo, pero sí lo que se imprime:
  `capa-estilo-v14`. **Estos casos conservan el estilo, con el título y el aviso:**
  - **Se pierde una advertencia**, sola o junto con otra cosa para el cliente («Un frasco de miel en la mesa,
    no apto para bebés»). En el examen pagado, el diseño de siempre imprimió advertencias a medias, y eso es
    peor que dejarla fuera entera y decírselo al dueño. Es la misma regla de «Una advertencia que nadie puede
    imprimir no le quita el estilo a la pieza».
  - **Lo que se pierde habla de alérgenos o seguridad** («con trazas de…», «contiene…», «no apto…»),
    aunque los dos modelos digan que es para el cliente: cuenta como advertencia (lista cerrada,
    `_CAUTION`). Es solo el último freno: antes deciden las etiquetas y el juez.
  - **Algo de lo que escribió es privado**, así lo diga un solo modelo: el diseño de siempre lo leería
    todo. Esto vale para este cambio de diseño: los caminos de antes (`texts_refused`) le siguen
    mandando todo el tema al diseño de siempre, como en `main`.
  - **Una frase que un modelo da por privada y el otro por advertencia** se trata como una advertencia
    que nadie puede imprimir: la pieza conserva el estilo, la frase queda fuera y el aviso la cita.
    Excepción: si no hay escena de donde sacar el título ni producto ni datos del negocio, sale el
    diseño de siempre, como antes, y ese diseño sí la lee.
  - **Es otra versión de una pieza que ya tiene el estilo** (`keeps_style`): no cambia de diseño ni se
    bloquea.
- **El mensaje para el cliente que va dentro de la frase de una foto lo buscan dos modelos, y el código comprueba**
  (`style_message`, m-25042550; 2026-12-23; `capa-estilo-v15`). «Una guitarra de abeto colgada en la pared, con estuche
  incluido» sale como «Guitarra de abeto» y «Con estuche incluido», siempre con palabras del dueño. Las listas de
  palabras que lo hacían antes abrieron 0 de 20 ideas sin ver, y se quitaron.
  1. **El marcador** (Sonnet, `mensaje-en-la-frase-v1`) copia el nombre de la cosa y el mensaje. **Se le pregunta dos
     veces al mismo tiempo, y solo se sigue si las dos respuestas copian lo mismo**, sin contar mayúsculas, tildes ni el
     signo del final. Con una sola respuesta, en 7 de 132 frases copió otra cosa de una corrida a la otra, y de ahí
     salieron los dos errores que se imprimieron en CAPAESTILO-011.
  2. **El código** comprueba que las dos partes están en la frase letra por letra y una sola vez, y saca los trozos que
     quedarían fuera. Un número, un día, un «no» o un «solo» entre ellos cierra la frase sin preguntar más.
  3. **El juez** (Sonnet, `juicio-del-mensaje-v3`) dice qué es cada trozo, qué son el título y el mensaje, y copia todo
     aquello de lo que se podría decir el mensaje. El código cierra si es más de una cosa o si no es la del título.
     Una palabra que está dentro del título («chocolate» en «barra de chocolate oscuro») es la del título, salvo que
     también esté en otra parte de la frase. Cómo funciona el negocio por dentro (sus proveedores, sus turnos, sus
     cuentas, los arreglos del local, lo que todavía le falta) es privado; el horario y los días de entrega, no.

  **Cuándo se pregunta:** una vez por pieza, después de revisar la primera respuesta, si la foto no es del dueño, no
  hay producto, escribió una sola frase, alguna etiqueta dice que es para el cliente, ninguna dice que es un encargo o
  algo privado, y la pieza no imprime ya ese mensaje aparte. En las 71 ideas ya usadas son 34. Lo que se les pide a los
  otros dos modelos no cambió ni en una letra, con mensaje o sin él, en la primera respuesta.

  | Qué pasó | Qué sale |
  |---|---|
  | El marcador no ve un mensaje, sus dos respuestas no copian lo mismo, o una llamada falla o no contesta a tiempo | Lo mismo que antes |
  | Todo está bien | El nombre de título y el mensaje entero debajo. Una advertencia, solo si cabe en todas las recetas |
  | El juez duda o ve que falta algo; o el nombre o el mensaje no caben | El diseño de siempre (`fact_in_scene`) |
  | Se pierde una advertencia, así la vea una sola etiqueta | El estilo, y el aviso cita la frase |
  | Es un encargo, algo privado o solo de la foto | El estilo, y el aviso cita la frase |
  | Se cierra y no queda ningún título posible | Lo mismo que antes: cerrar nunca deja la pieza peor que sin este paso (salvo lo privado, los encargos y las personas: abajo) |

  **Si el juez dice que algo de la frase es privado o un encargo, o que el nombre es de una persona, el programa no usa
  ninguna palabra de esa frase como título** («Pedro», «Embargo», «Deuda»). El orden es: (1) el modelo corrige el título, una vez;
  (2) si tampoco sirve, el nombre del producto y, si no hay, el del negocio; (3) si no hay ninguno, el diseño de siempre, y en una
  versión nueva de una pieza se queda la anterior. Cuando es privado o un encargo, además, la corrección se pide desde cero y
  sin la frase, un título del modelo con una palabra de ella se rechaza, y quien escribe el diseño de siempre tampoco la recibe.
  Ahí dos palabras cuentan como la misma si empiezan por las mismas cuatro letras («debe» y «deben», «Pedro» y «Pedrito»),
  aunque a veces se rechace un título bueno, que solo cuesta una corrección. El nombre exacto del producto o del negocio
  sí puede ser el título aunque comparta una palabra con la frase («Pan de Casa»). Si está guardado todo en mayúsculas, el
  programa lo escribe con mayúscula inicial («TALLER ANDINO» sale como «Taller Andino»); las siglas («JM», «BBQ») quedan igual.
  **El aviso** dice que nos pareció privado y pide revisar el texto de la publicación; si ese texto ya lo dice con las mismas
  palabras, pide quitarlo. Un encargo se avisa como los demás encargos.

  **Tiempo:** el límite de cada llamada es de 12 s **por cada fase de la red** (esperar turno, conectar, que tiene 5 s, enviar y recibir),
  sin reintentos: una que sea lenta en todas puede tardar unos 41 s. No se pregunta si a la pieza no le quedarían 110 s para
  corregir sus textos, contando 12 s por llamada; si alguna tarda más, la corrección o su revisión pueden no caber.
  **Dinero:** cada una
  aparta lo que pueden costar sus propias palabras, no las de quien escribe, que lleva la foto. **El aviso** de la frase
  que se cierra solo habla de la foto si alguien vio una escena en ella.

  La decisión se guarda con las etiquetas y con la versión de los dos textos de instrucciones, y se comprueba otra vez
  cada vez que la pieza se dibuja. Una segunda redacción o un reintento no la pagan de nuevo. Se guardan
  también las dos respuestas del marcador. Todas las llamadas cuentan en el límite de US$0,12 de la pieza y en el mismo
  registro de costos. **Cuánto más cuesta y tarda una pieza** (estimado con las llamadas guardadas de CAPAESTILO-011, sin
  medir todavía):

  | Camino | Costo, con las instrucciones ya en la memoria de Anthropic | Costo, sin ellas (la primera pieza en 5 minutos) | Tiempo |
  |---|---|---|---|
  | Dos marcadores, sin juez | US$0,0037 | US$0,0101 | 1,3 s |
  | Dos marcadores y el juez | US$0,0066 | US$0,0175 | 2,9 s (5,2 s en 1 de cada 20) |

  **Por qué el juez es Sonnet 5.6 y no Haiku 5.5:** con
  las mismas instrucciones abrió bien 12 de 15 casos nuevos contra 6, y tardó 1,5 s contra 3,7, por US$0,0022 más.

  **Límites:** «en diciembre», «por encargo», «entre semana» y otras condiciones que no están en las listas del código
  dependen solo del juez, si quedan fuera. Si los dos modelos se equivocan igual, el código no sabe si una palabra que
  quedó fuera importaba, ni de quién se dice el mensaje. Si se pierde una advertencia y nadie está seguro del nombre de la cosa,
  no hay título posible y sale el diseño de siempre, como antes. **Falta medirlo** con las
  ideas que nadie ha visto. En los casos nuevos de desarrollo no llegó a la meta por uno que se imprimió (N28), de
  resultado discutible.
- **Si el modelo dijo una frase del dueño con otras palabras y no pasó, el programa pone la del dueño**
  (m-25042550, `_in_their_words`): entera, tal como la escribió y sola, en el mismo hueco, si cabe y pasa las
  demás reglas (día, límites, advertencias, notas, encargos, horario). Nunca se corta, nunca se unen dos y no hay
  otra llamada; se hace después del último turno, así que lo que se le pide al modelo no cambia. Si no cabe, sale y se cita, como antes.
  Un horario escrito en la idea y no guardado sigue sin imprimirse.
  **Solo la pone si todo lo demás que el dueño escribió para el cliente queda también en la imagen**: lo que falta puede ser su
  condición, y ninguna lista dice cuál lo es. Si no, sale y se citan todas. Un encargo sobre la foto («Que no salga gente en
  la foto») nunca lo pone el programa, aunque los dos modelos lo llamen consejo. Si dos frases se esperan una a la otra (una oferta
  y su condición, las dos dichas con otras palabras), pone las dos o ninguna.
- **Una oferta no sale sin la frase que tiene al lado** (m-25042550, `_offers_alone`): en «Descuento del 20 % en tortas. Pagando en
  efectivo.» la segunda es la condición, esté antes o después. Si una frase del dueño ofrece algo gratis, por menos o con un precio
  (`style_check.offers_in`, con las palabras que ya usaba el revisor) y la de al lado, también para el cliente, no está en la imagen, la
  oferta sale también, la haya copiado el modelo o la haya dicho de otra forma, y el aviso cita las dos juntas y en su orden, y pide agregarlas juntas, también cuando la pieza pierde el estilo. **Límites:** solo
  mira la frase anterior y la siguiente, y no ve la oferta que no usa esas palabras («La revisión no se cobra»).
- **La imagen de siempre no promete lo que solo dice la escena** (m-25042550, `style_fallen`). Quien escribe
  los textos de hoy no sabe qué leyeron los dos modelos, y de «Un helado sin azúcar en una copa, junto a una ventana»
  sacó el título «Helado sin azúcar». Cuando una pieza pierde el estilo, el código mira sus textos: ninguno niega («sin»,
  «no») algo que solo niega una frase que no es claramente para el cliente. Si pasa, **una** llamada más, dentro de los
  US$0,12 de la pieza (paso `-103`, un turno, sin segundo arreglo); si falla, si repite lo mismo o si no queda dinero, el texto
  sale y el título es del programa. Lo que se reescribe después porque el dibujo no cupo pasa por la misma regla, sin otra
  llamada. **Límites:** no ve una promesa que no niega nada («helado artesanal»), y si ningún modelo leyó
  las frases, no mira nada. Una pieza que nunca iba a llevar estilo no pasa por aquí.
- **El título del programa** (`program_title`, un solo lugar para las palabras): el nombre del producto como está guardado y
  nunca cortado; «Les contamos» si no hay producto, si no cabe o si ya está al lado; el nombre del negocio
  solo si «Les contamos» no cabe, o antes que él si el título sería el único texto de la imagen. Queda anotado en la pieza (`layer_program_title`, y en la versión de la capa) para poder contarlo.
  **También salva el estilo de una pieza a la que solo le falla el título:** si nada más quedó fuera y cada frase
  que el dueño escribió es para el cliente y está entera en la imagen (`tells_all`), lleva el título del programa. Nunca con una advertencia, un encargo,
  una nota, una escena ni un horario sin guardar; y si después una frase no cabe en el dibujo, el título tampoco va solo.
- **Lo que se sabe y se deja así:** una pieza puede llevar el estilo sin decir ninguna frase del dueño cuando la única que
  escribió es un horario que no guardó en «Tu negocio»: el aviso la cita.
- **Varios productos con el nombre que eligió el dueño** (m-25042550). Si nada dice cuál es, cuentan las
  advertencias de **todos** (`StyleLayerRequest.alike`), para la lista cerrada y para el aviso. El resto
  de sus descripciones no prueba nada ni se imprime. Si una no se puede leer, vale como una advertencia
  que falta y el aviso lo dice. Solo en ese caso cambian las llamadas: llevan esas frases, una vez cada
  una, para etiquetarlas.
- **El encargo dice quién escribió el tema** (`content_briefs.media`, claves `topic_typed` y
  `topic_unsure`; sin migración). Lo que el dueño escribió es suyo con producto o sin él: prueba datos y
  sus advertencias van enteras o sale el aviso. **Solo cuenta lo que dice el texto al crear la
  publicación:** lo que borró, o no está en la tarjeta que eligió, no se imprime. Lo que propuso un ángulo,
  o una versión de «Mejorar mi texto», no prueba nada; si el dueño la cambia, solo es suyo lo que
  escribió. Una frase mezclada, una de la tarjeta sobre algo que él había escrito, o todo el tema de un
  encargo anterior a esto, no prueba nada, pero una advertencia que traiga se trata como suya
  (`creative/topic_source.py`).
- **Una escena da el tema, no datos.** Sin foto propia, la pantalla pide «Qué se ve, dónde y cómo se
  siente». Si los dos modelos dicen que una frase es una escena (`escena`), la pieza sale con el estilo y
  un título sobre su asunto: las palabras que ambos copiaron de la frase, comprobadas por el código, sin
  lo que la frase afirma («Un pan», no «Un pan sin gluten»; «Músicos», no «Cuatro músicos»). Si no consta
  que la escribió él, el título seguro es solo la cosa: «Collar», no «Collar de oro». Si no se distingue
  cuál es («deliciosa torta»), no hay título seguro. **El título dice la cosa, no dónde está en la foto:**
  de «Que salga un gato dormido encima de un libro abierto» queda «Un gato dormido», sin pagar otro turno.
  Solo se corta un título que ya se podía imprimir, en «encima de», «debajo de», «al lado de», «junto a»,
  «delante de», «detrás de» o «al fondo de», y si detrás no hay más que una cosa con su artículo («un», «una»,
  «el», «la»…) y sus adjetivos, sin otro «de» (`without_its_place`): «encima de nueces picadas» y «encima de
  una cama de nueces» no se cortan. «En», «sobre» y «con» pueden decir qué es o con qué condición («descuento en la
  segunda copa», «un pan con su relleno de nueces») y no se cortan. Tampoco lo
  que el dueño pidió escribir («Ponle el título…») ni una frase para el cliente. Y un encargo con un «no»
  («Que no salga un gato») no da ningún título. En uno que pide escribir unas palabras («Que se lea No apto para
  niños») el «no» es de ellas y se imprimen enteras; si el «no» quedó fuera de las palabras que dieron los modelos,
  no se imprime nada de él. Los encargos y las pruebas siguen en
  `nothing_to_tell`.
- **De una escena con un dato solo se imprime el dato** (m-25042550). «Una mesa de madera, y los lunes la
  segunda copa va por la casa» ya no sale entera: solo en el texto de «Describe la escena» (nunca en «Usar
  mi foto»), el código corta cada frase por «, », «; », « · » y «, y », y los dos modelos etiquetan cada parte como
  una frase más. La parte para el cliente sale sola, con las palabras del dueño y su primera letra en mayúscula, si los dos coinciden en
  todas y si sola dice lo mismo: `style_scene_clauses` tiene la lista cerrada de formas que valen (cuándo,
  «abrimos…», «hay música», «2x1», «domicilio gratis», «solo para mayores…», «la segunda copa va…»). No sale si lo que
  queda por fuera trae un día, fecha, hora, momento («al atardecer», «en vacaciones»), número, precio, edad o condición («no», «sin», «solo», «si»,
  «desde», «hasta», «por», «con», «para»…; el código no distingue «con manteles» de «con
  tarjeta de socio», así que «con» siempre cuenta): «Una terraza los lunes, 2x1 en cervezas» perdería el día, y por lo
  mismo «Una mesa con dos copas, los lunes no abrimos» se queda en el aviso. Tampoco si le falta el sujeto («cuesta $20.000», «no apto
  para bebés»), si señala algo de antes («la hacemos», «la mitad va gratis») o si detrás viene un lugar. En la
  duda no sale nada de la frase y el aviso la cita entera; si lleva una advertencia, vale la regla de
  la que nadie puede imprimir. Las peticiones solo
  cambian en escenas con más de una parte. Falta su examen con pago.
- **Lo que el dueño escribió no se pierde sin que lo lea.** Cada frase suya termina en una de tres: (a)
  sale en la imagen (sus palabras, juntas y en orden, en un mismo texto, sin mirar tildes, mayúsculas ni
  puntuación: `says_whole`); (b) queda fuera en silencio solo si los dos modelos dicen lo mismo de ella, que es un encargo sin palabras que poner o una escena, y nada en ella le dice algo a un cliente (oferta, cifra, día, límite,
  advertencia: `_says_more`); (c) en cualquier otro caso queda fuera **con un aviso** que la cita. Si los
  modelos no coinciden, no se imprime: (c). De una frase que pudo escribir un modelo solo se avisa si le
  dice algo a un cliente. Si la advertencia y otra frase no caben juntas, gana la advertencia. Se guarda
  en `image_assets.params.layer_left_out` (el examen lee lo mismo en `StyleLayerResult.owner_left_out`)
  y el aviso va después de los demás, en la publicación, en «Crear publicación» y en el Planificador. Las
  advertencias (primero la que escribió el dueño y después las del producto), la descripción del producto
  que no se pudo leer o que puede ser de varios, lo que solo el dueño sabe si advierte, las demás frases y
  las que están en renglones que nadie sabe unir van **cada cosa en su recuadro y con su propio paso**
  (`left_out_notices`, `DraftDetail.notes`). Si otro recuadro ya cita algo que falta, el último sigue de él
  («Tampoco pusimos en la imagen…»). Cada uno cita la primera, antes las que traen un dato, y **dice cuántas faltan**: al
  agregarla sale la siguiente. De una escena con algo más basta agregar el dato entero, si el código sabe cuál
  es, sin nada antes que lo niegue (`is_told`): «Con trazas de nuez» sí; «nuez» o «sin trazas de nuez», no. De una advertencia, una escena con algo más o una
  frase en varios renglones el aviso cita hasta 140 caracteres; si es más larga se corta la escena, nunca
  el dato («…, los lunes la segunda copa va por la casa»), y si no se sabe cuál parte es, va entera. Las
  demás citas también llegan a 140 y, si son más largas, se cortan entre palabras. El recuadro de los renglones dice cómo arreglarla.
  **Un día o una fecha que escribió para la pieza son datos suyos** si la frase impresa es la suya, entera, y
  no trae ninguna hora ni dice cuándo está abierto el negocio («estamos», «te esperamos», «abierto», «turnos»…)
  (`_Rules.proven`); no valen en otra frase. Las horas salen solo del horario guardado, y un precio, solo del
  catálogo: «Estamos los domingos desde las 9 a. m.» no se imprime y el aviso la cita. **Una frase con
  día o fecha solo sale si todo lo demás que el dueño escribió para el cliente está entero en la imagen**
  (`_dated_alone`): en «Los lunes hay sopa. Solo para socios.» la segunda puede ser la condición de la primera, y
  ninguna lista dice cuál lo es. Se mira en los textos finales, también cuando uno no cabe en el dibujo. Si la pieza salió sin el estilo, el aviso
  compara con los textos de la imagen de siempre (`style_missed`). **Ninguna frase con un «no» se pierde en
  silencio** (`Reading.denied`): si los modelos la toman por un encargo o una escena y no está en la imagen, el aviso
  la cita, con el estilo o sin él; solo calla la que nombra la foto misma («Sin personas en la foto») y no pide
  palabras, y la que los dos modelos dan por privada. Esas frases van juntas en su propio recuadro, el último
  («Tomamos esta frase como una indicación para nosotros…»): nadie agrega «Que no salga gente», y en la fila de
  una en una taparía las que siguen. Las palabras que un encargo pide escribir sí van en la fila. Una frase sobre la foto misma («Que no salga gente en la
  foto») que ningún modelo da por algo para el cliente va también en ese último recuadro. Si algún modelo la dio por algo
  para el cliente se queda en la fila, pero al final: un límite («No más de 2 por persona») nunca espera detrás de ella. «No
  incluye los muebles de la foto» no está escrita como un encargo y conserva su lugar. **Si los modelos toman por una frase para el cliente un encargo de
  escribir** («Que se lea No apto para niños»), se imprimen solo las palabras pedidas. Del encargo se quita
  únicamente su comienzo, de una lista cerrada («Que se lea», «Que diga», «Que ponga»…, con «en la foto» o «en la
  imagen» y los dos puntos que van justo después; «Escribe», «Pon» y los demás imperativos, solo con la imagen nombrada ahí mismo, «Escribe
  en la imagen: …», porque «Escribe: Hola y te enviamos el menú» se le dice al cliente y va entera); todo lo que sigue va entero, también lo que está antes de otros dos puntos («Solo para
  socios: Copa gratis»). Si no se separan con seguridad, no se imprime nada y se cita la frase entera. Al agregar la frase con «Cambiar el texto de la
  imagen» o al texto de la publicación, el aviso se va, y una pieza publicada no lo muestra. De un encargo que
  trae palabras para imprimir («Escribe: …») que faltan, el aviso cita esas palabras. **Límites:** en una escena, el código no ve «trazas de nuez» si los dos
  modelos la llaman escena. Y avisa de más: «No uses esa foto» lleva un «no», y «Cuatro músicos», una
  cantidad.
- **Las propuestas de estilo conservan su revisión** (`revision-estilo-v4`), byte por byte la que pasó
  su examen no visto; las publicaciones y «Cambiar textos» usan la `revision-estilo-v6`.
- **Avisos.** Si salió sin el estilo, la página de la publicación, el resultado de «Crear publicación»
  y el panel del Planificador lo dicen con un solo paso siguiente. Tienen frase propia los motivos
  que el dueño puede resolver (no hay diseño, el precio o los datos no caben, falta el logo, el
  recorte o una foto del estilo); los demás comparten una. Si falla una versión nueva, se lee que la
  anterior se mantiene. El código y el detalle siguen siendo del equipo (`style_notices.py`).
- Una imagen con estilo no muestra los avisos «no tiene colores» o «no tiene tipografía» de la marca:
  sus colores y su letra son los del estilo.
- **Apagado, «otra versión» de una pieza con estilo sale con el diseño de hoy y lo dice**
  (`switched_off`): la anterior queda guardada y se puede aprobar desde sus botones «Versión 1»,
  «Versión 2». Cuesta una lectura, y solo al pedir otra versión; una pieza nueva no lee nada. Al
  encenderlo otra vez, la siguiente versión vuelve a tomar el estilo.
- **«Se mantiene la versión anterior» no ofrece intentarlo de nuevo si el archivo ya no está**: la
  causa guarda cuál falta (`brand_style:file_missing:logo`, `:cutout`, `:photo`).
- **Dice «y no gastaste creaciones» solo donde se devuelve todo.** Un Clip y un video por partes no lo
  dicen: sus partes tienen cobros propios, que no vuelven si se mantiene la versión anterior. Un plan sin límite
  tampoco: ninguna pantalla le habla de creaciones.

### 2.8 El recorte del producto: dónde vive y cómo lo usan las recetas

- **Tabla nueva `product_media_cutouts`** (RLS, mismo molde que `product_sticker_characters`):
  `tenant_id`, `brand_id`, `product_id`, `source_media_id` (la foto de `product_media`),
  `version` (`UNIQUE (tenant_id, source_media_id, version)`), `method` (`seedream_key` ·
  `claude_outline`), `key_color` (`green` · `magenta`), `attempt` (1 o 2: el segundo intento con la
  otra clave cuando salta el rechazo por halo), `status` (`pending` → `ready` · `failed`; `ready` →
  `approved` · `rejected`; `approved` → `retired` cuando otra versión de la misma foto se aprueba),
  `approved_by`, `approved_at`, `object_key` (WebP con alfa), `raw_object_key` (la imagen del
  proveedor como llegó, para volver a recortar sin pagar), `outline` (`jsonb`, los polígonos cuando
  es contorno; la foto real no se copia), `bbox`, `halo_metric`, y procedencia: `model_id`,
  `prompt_version` (`recorte-foto-v2`), `pipeline_version`, `pricing_table_version`, `quoted_usd`,
  `cost_usd`, `vendor_request_started_at`, `creation_charge_id`, `request_key` (`UNIQUE`).
- **Un recorte aprobado por foto a la vez:** índice único parcial
  `(tenant_id, source_media_id) WHERE status = 'approved'`. Aprobar uno nuevo y pasar el anterior a
  `retired` van en **una sola transacción**, con la fila de la foto bloqueada.
- `request_key` es `UNIQUE (tenant_id, request_key)`.
- **Es por foto, no por pieza:** se pide una vez al subir o elegir la foto, en `creative_jobs`
  (`kind = product_cutout`) por el `creative-worker`. Los archivos van a R2 fuera de `t/` (el bucket
  bloquea borrar bajo `t/`), con la ruta que fije el ingeniero siguiendo `ObjectGate`.
- **La foto original nunca se toca.**
- **Candado y borrado.** Un recorte que fija una pieza (`piece_layers.cutout_id`, FK `RESTRICT`)
  no se borra; por la cadena, tampoco su foto: el disparador de lápida de `product_media` (ADR 49
  §2.6) también rechaza la lápida si la foto tiene un recorte fijado por una pieza. Quitar una foto
  libre borra sus recortes en el orden de ADR 39 / ADR 47 (**escribir → confirmar → borrar**):
  lápida en la fila del recorte en una transacción con la foto bloqueada → borrar los objetos de R2
  → borrar las filas; el conciliador diario termina lo que quedó con lápida. Un recorte `retired`
  o `rejected` que ninguna pieza fija se puede purgar por el mismo camino.
- **Cómo lo usa la receta.** Al componer **una pieza nueva**, el hueco `product.photo` busca el
  recorte **aprobado** de esa foto y lo fija en `piece_layers.cutout_id` (§2.7); al recomponer usa
  el fijado: `seedream_key` → los marcos `cutout_*`; `claude_outline` → la foto real con la máscara
  `product.outline`. **Sin recorte aprobado** (pendiente, rechazado, fallido o nunca pedido) el motor
  usa la foto dentro del disco, como ya hace. La pieza fija el `cutout_id` (y con él, su versión).
- **Precio:** una entrada propia `per_product_cutout` = US$0,045 en la tabla de precios **v11** (mismo valor que `per_sticker_character`, pero separada para que el registro de costo
  distinga recortes de figuritas). El segundo intento se cotiza y se cobra aparte; el contorno se
  cotiza por tokens de `claude-sonnet-5-5`, ya en la tabla. Costo [V+H]: ~US$0,45 al mes hoy y ~US$11
  con 100 negocios (`docs/decision-recorte-de-producto.md` §3).
  Es costo nuestro registrado: **el recorte no consume creaciones del dueño** (F8; las figuritas sí)
  y su `creation_charge_id` queda nulo.

#### Adenda (2026-12-22, m-25042551): cómo quedó construido

Completa lo de arriba; donde no coincide, vale esto. Las diferencias de regla salen de RECORTE-004
(`docs/decision-recorte-de-producto.md` §9).

- **Dos cambios de estado nuevos,** pedidos por el diseño de la pantalla: `approved → retired` sin
  reemplazo («Dejar de usarlo») y `rejected` · `retired → approved` (el dueño cambió de opinión, sin
  llamada nueva). Sigue habiendo un solo aprobado por foto. Aprobar vuelve a leer el estado y que la
  foto exista, con la fila de la foto bloqueada; si no, se niega.
- **Un estado más del trabajador:** `failed → ready`. Si ninguna clave da un recorte que pase la
  regla, el dueño ve el mejor de los rechazados, no el último, siempre que la clave no se vea a
  través del producto.
- **`object_key` es la imagen que el dueño mira, en los dos métodos.** Del contorno también se guarda
  una vista previa; la pieza se dibuja con la foto real y `outline`, más `photo_width` y
  `photo_height`.
- **`key_left` reemplaza a `halo_metric`:** parte del producto visible que aún tiene el tono de la
  clave. `pipeline_version` (`recorte-key-3`) cubre el recorte **y** la regla que lo juzga.
- **`key_color` lo elige el trabajador** al empezar la llamada, porque sale de los píxeles de la foto.
- **La fila sobrevive a la foto** (`ON DELETE SET NULL` en `source_media_id`): es la procedencia de
  una llamada pagada. Una fila sin foto no se lista, no se aprueba y no se recorta. **Pendiente:** los
  archivos del recorte de una foto quitada siguen en R2; falta el borrado diario que describe este
  apartado, que además depende del bloqueo de 90 días del bucket.
- **El candado de aprobación está en la base:** un disparador de `piece_layers` rechaza un `cutout_id`
  que no esté aprobado, salvo que la misma pieza ya lo tuviera fijado.
- **El recorte automático está apagado** *(nuestro, pendiente del fundador)*: RECORTE-005 no confirmó
  la regla. Hoy un recorte solo empieza cuando el dueño lo pide (`request_cutout`). La constante
  `CUT_NEW_PHOTOS_AUTOMATICALLY` (`creative/product_cutouts.py`) lo vuelve a encender.
- **Producto eliminado** (`is_active = false`): no se lista, no se pone en cola, no se recorta ni se
  paga, tampoco con un trabajo ya en cola.
- **Qué lo dispara con el automático encendido:** cada foto **nueva** de un producto (`CatalogService.add_media`), con
  `QUALIFY_BRAND_STYLE` encendido para el negocio. No se recortan solas las de negocios cuyo rubro
  guardado es inmobiliaria o viajes. **Las fotos que ya estaban no se recortan al encender:** el dueño
  lo pide foto por foto y, mientras tanto, se usa su foto completa como hoy.
- **Tope diario: 25 fotos por negocio** (día del negocio), subidas o pedidas. El segundo intento y el
  contorno de una misma foto no cuentan aparte. Lo que pase del tope no se recorta solo; el dueño
  puede pedirlo al día siguiente.
- **Costo por foto:** US$0,045; con segundo intento, US$0,09. El tope cuenta fotos nuevas: 25 en un
  día son como mucho ~US$2,25, pero no es un techo diario, porque el segundo intento pedido hoy para
  una foto de días anteriores no cuenta. Ningún paso se paga dos veces: el sello `vendor_request_started_at` se escribe
  antes de cada llamada.
- **Un solo tipo de trabajo** (`product_cutout`), en la cola de Seedream. Si el interruptor se apaga
  con trabajos en espera, terminan sin pagar.
- **El contorno queda retirado** *(decisión del fundador, 2026-12-22, m-25388106)*: falló en las 12
  fotos de RECORTE-005. No se abre ni se paga ninguno; «Probar de otra forma» es la otra clave, solo
  si no se ha probado y la regla aceptó el primer recorte. Si esa otra clave es magenta sobre un
  producto morado, termina sin pagar. Si la otra forma no da nada, el primer recorte vuelve a
  `ready` (`rejected → ready`) para que el dueño decida. Las filas `claude_outline` ya guardadas
  siguen sirviendo (se usan, se aprueban, se rechazan).
- **`QUALIFY_BRAND_STYLE`:** `on`, o una lista de UUID de **negocios** (`tenant_id`). Cualquier otro
  valor, o una lista con una entrada que no sea UUID, es apagado. Se lee solo en `brand_style_enabled`.

### 2.9 Bianki se carga con un comando de administración

Un comando (`just brand-style-load --tenant <uuid> --brand <uuid> --file <system.json>`) sube los
assets de la marca a R2, valida el documento `ported_v0`, inserta la versión `origin = ported` y una
activación `kind = admin_load`, todo con `tenant_session` del negocio indicado. **No es una
migración de datos:** una migración correría en cada entorno y metería datos de un cliente en la
historia de Alembic. El mismo comando sirve para el camino de «estilos cargados a mano por el
equipo» si la Fase 3 se aparca.

*(Cómo se corre, m-25042546)* `just brand-style-load --tenant <uuid> --brand <uuid> --folder
<carpeta> --source <de dónde viene> --loaded-by <quién> [--out <carpeta>] [--apply --confirm-target <host-bd>/<bd>/<bucket> --confirm-business "<negocio>/<marca>"]`. En vez de
`--file` recibe una carpeta que nunca entra al repositorio: `style.json` (las imágenes como
`asset://<nombre>`), `content.json` (`{receta: datos}` con los que se hace el control de render) y
`assets/<nombre>.png|jpg|webp`. Sin `--apply` es un ensayo: valida, dibuja cada receta en el
servicio de render y no escribe nada. Las imágenes del estilo se guardan como fotos de la Galería
de la marca (una con transparencia se rechaza, porque ahí quedaría en JPEG); las fuentes son solo
las de la lista cerrada. El contraste que no llega queda como aviso, solo para `origin = ported`
(decisión del fundador, 2026-12-21).

**En producción.** No hay `just` en la imagen y no se usa `exec` en `reflex` (tope de 768 MB): es un
contenedor de un solo uso de la imagen de la app (servicio `api`, con la red y las variables del
compose), con la carpeta montada en solo lectura. El servicio `render` debe estar arriba.

```bash
cd /opt/qualify/current
docker compose --env-file /opt/qualify/.env.prod --env-file deploy/release.env \
  -f deploy/docker-compose.prod.yml run --rm --no-deps -T \
  -v <carpeta-en-el-servidor>:/load:ro api \
  python -m qualify_api.creative.brand_style_load --tenant <uuid> --brand <uuid> \
  --folder /load --source "<de dónde viene>" --loaded-by "<quién>"
```

Eso es el ensayo. Muestra la base de datos, el bucket, el entorno, el negocio, la marca y el hash
del documento. Para escribir se agrega `--apply --confirm-target postgres/qualify/<bucket> --confirm-business "<negocio>/<marca>"`, con los
mismos valores que mostró el ensayo (los nombres deben coincidir exactamente con los de la base de
datos). El ensayo dice cuántas imágenes se agregarían a la Galería del negocio; quedan con el título
«Imagen del estilo de tu marca». El dueño no las ve entre sus fotos ni puede elegirlas: están en un
grupo aparte de la Galería, y las del estilo en uso, en «Tu marca» (m-25389266). No cuentan en los 60
medios de la Galería: con la Galería llena el estilo se carga igual, y el dueño sigue teniendo sus 60
(decisión del fundador, 2026-12-23). Una foto que el dueño ya tenía con los mismos datos sigue siendo
suya y sigue contando. Ese título es lo
único que las distingue: **no hay que cambiarlo**, y antes de publicar el cambio hay que revisar que
cada negocio con estilo cargado lo conserve. Si falla a medias, dice cuáles quedaron guardadas; no se activa nada
y repetirlo no las duplica. La carpeta debe poder leerla el usuario del contenedor (uid
10001); para `--out` hace falta otro montaje en el que ese usuario pueda escribir
(`-v <salida>:/out`, `--out /out`). `--apply` se rechaza con una base de datos local y el bucket de
producción.

### 2.10 El modelo de las propuestas, la guardia de precio y la tabla de precios

- **Modelo (Opus 5.5 decidido por el fundador el 2026-12-01, F7; *(nuestro)* esfuerzo `high` y que
  sea un ajuste que puede cambiar):** `claude-opus-5-5`, esfuerzo `high`,
  esquema `v1`, prompt `estilo-marca-v7`. SISVIS-002: Opus US$0,13–0,17 y 48–68 s por ronda de 3,
  6/6 válidas a la primera y 1 descartada en el render; Fable 5.2 US$0,46–0,56 y 103–136 s, 6/6 y
  ninguna descartada; calidad parecida **a ojo de un solo juez**, una corrida por negocio, dos
  negocios. Fable además no está en la tabla de precios.
- **`requested_n` es un parámetro de la ronda: 4** (S2 y F5). Rondas por marca (F6): la primera
  automática y gratis, dos más a pedido sin costo, y desde la cuarta cada ronda consume una
  creación (`creation_charge_id`).
- **Costo por ronda [V+H]:** US$0,13–0,17 por 3 propuestas medido; ≈ US$0,17–0,23 por 4 si escala
  lineal (sin medir). Por negocio al mes, con una ronda automática y dos más a pedido: ≈ US$0,5–0,7
  el primer mes y casi nada después.
- **Guardia de precio:** antes de la llamada se cotiza con la tabla vigente (precio por token de
  Opus 5.5 × el máximo de tokens permitido) y se rechaza si pasa el **tope por ronda: US$0,50,
  guardia dura** (F7). La tabla de precios **v11** agrega la entrada `brand_style_round` con ese tope
  y su fuente.
- **Disparo automático, una sola vez por marca:** la **primera** vez que «Tu marca» cumple el
  mínimo (F3, enmendada el 2026-12-22: **el logo y una foto limpia de un producto** *(nuestro: que la
  ronda espere a la foto)*; antes, solo el logo), se encola una ronda con
  `request_key = hash(brand_id, 'auto_first')`; nunca en el Alta. Cambiar después el logo o el
  producto **no** vuelve a disparar una ronda pagada: toda ronda posterior es una acción del dueño
  («Ver otras opciones», `trigger = owner_more_options`, con su propia `request_key` por toque),
  con el conteo de F6.
- **Asistido:** la IA propone, el dueño elige (`kind = choose`); nada se activa ni se publica solo.

#### Adenda (2026-12-22, m-25042555): cómo quedó construido *(nuestro)*

- **Dónde está.** Reglas y lecturas: `creative/brand_style_rounds.py`. Trabajo pagado:
  `creative/brand_style_round_ai.py` (`kind = brand_style_round`, en el mismo pool de Seedream que los
  contornos). Datos y muestras: `brand_style_samples.py`. Palabras: `brand_style_texts.py`. Qué queda de cada
  propuesta antes de dibujarla: `brand_style_candidates.py`. Petición:
  `qualify_creative/brand_system/proposals.py`. Migración 0209. La tabla de precios es la **v12**, con
  `per_brand_style_round_max` = US$0,50 en `claude-opus-5-5`.
- **Una llamada por ronda y nunca dos.** La marca de tiempo se escribe antes de llamar y la respuesta
  va a R2 antes de leerla o de anotar su costo. Tras una caída, o un error de la base, se sigue con la
  respuesta guardada y se anota una sola vez. Solo se reintenta lo que con seguridad no se cobró:
  servicio ocupado o render caído, hasta 30 minutos.
- **Un despliegue en medio de la llamada la pierde.** La llamada tarda ~100 s y Docker deja 10 s al
  worker: queda por decidir con el fundador (`stop_grace_period`). La ronda se cierra sola unos 5 o 6
  minutos después (`uncertain`), se anota la cotización, el dueño lee que se interrumpió y puede pedirla
  de nuevo sin gastar una de las tres. Una ronda automática perdida así se abre **una vez más**; si
  también se pierde, solo la pide el dueño. Quien la dispara (m-25042552) tiene que volver a pedirla.
- **Antes de pagar** se abren el logo, las fotos y los recortes que se van a dibujar. Si falta uno, la
  ronda termina ahí, sin costo.
- **Un trabajo cancelado o muerto** no deja la marca bloqueada: la siguiente lectura o petición cierra
  su ronda, con lo que ya tenga guardado. Si la respuesta de Claude quedó en R2, se conserva y se anota
  lo que costó de verdad; si no, la cotización. Un error al anotar no rompe la pantalla: la ronda sigue
  abierta y se intenta en la lectura siguiente.
- **Cola.** Las rondas automáticas van en el carril más bajo (`nightly`): lo que pide un dueño se toma
  antes. Corre **una a la vez por cuenta**, sumando todas sus marcas, y **dos en toda la cola**. No
  gastan los dos cupos de la cuenta ni los siete comunes: lo que pide un dueño no espera por ellas.
  Si el dueño pide opciones mientras la suya espera, **esa misma ronda** pasa al carril de lo que piden
  los dueños: no hay otra ronda ni otro cobro, y le quedan sus dos rondas extra. Si ya empezó, sigue
  igual. Supone los 10 cupos de Seedream (`QUALIFY_VENDOR_POOLS` sin cambiar). Con uno o dos cupos
  corre una automática a la vez y un dueño puede esperar a que termine; nada queda bloqueado.
- **Tope en dólares de una marca.** Cinco rondas pagadas en toda su vida, de US$0,50 como máximo:
  **US$2,50**. Vale para todas, también las que no tienen fila en `creative_engine_config` (sin fila no
  hay tope mensual en ninguna parte del generador). Si hay fila con freno, también se consulta.
- **Apagado del worker.** Cuando un despliegue le pide parar, la ronda no empieza ni la llamada ni otra
  revisión de textos: no marca ni aparta nada, y el siguiente worker sigue desde ahí.
- **Lo que no cabe se resuelve gratis** (`fit_candidate`), antes de Haiku y del dibujo. Una etiqueta que no
  entra se quita. Si el precio entero o el nombre de un producto no entran en la receta elegida, la
  propuesta toma otra de la biblioteca que sí los admita (la que deje más nombres enteros), y solo se descarta
  si ninguna admite el precio. **Los
  textos del dueño van enteros o no van**: cortados pierden su condición («Envío gratis…» sin la compra
  mínima, «…prematuros solo»). Una descripción que no cabe se omite, porque ninguna receta la necesita.
  Un producto cuyo nombre no toma ninguna receta en esa letra se omite: la muestra usa otro producto de
  la ronda o, si no hay, va sin nombre. A Opus ya se le pagó: antes no hay diseño que medir. Por eso la
  petición (desde `estilo-marca-v2`) le dice cuántos caracteres de precio admite cada receta, preguntados al
  mismo control que descarta, y cuántos tiene el precio más largo de la ronda. No mide horarios
  (ninguna muestra los lleva) ni fuentes propias (una propuesta solo usa la lista cerrada).
- **Cada candidata** pasa el validador, las palabras y el dibujo de tres muestras. **Solo cae por su
  dibujo o su contraste** (decidido el 2026-12-22, tras la primera ronda pagada: 0 de 8
  válidas, 6 de ellas por una etiqueta o por un nombre que nadie dibuja). Los colores, las letras y los componentes
  no se tocan nunca. Con al menos una buena la ronda queda `ready`; con ninguna,
  `failed`. No se paga una segunda llamada para completar las cuatro.
- **Palabras.** SISVIS-003 dejó pasar «Cien por ciento fruta». Una etiqueta o una frase de la cinta que diga de
  qué está hecho el producto, cómo se hace, cómo sale, qué no lleva o que es nuevo **se quita**, salvo que el dueño lo
  haya escrito; la propuesta sigue sin ella. **No llevar etiqueta es un resultado válido**, y una cinta con menos de dos
  frases no se dibuja. Primero van nuestras reglas (con las de m-25042550) y después la revisión de m-25042550
  (`style_check`), una llamada por candidata con su nombre y las frases que quedaron: Haiku parte cada
  texto en frases y dice de qué tipo es cada una, y el código busca la prueba en lo que el dueño guardó, nunca en un
  texto de Claude. Lo que no tiene prueba se quita; si Haiku no contesta, se quitan todas.
- **Una segunda pregunta a Haiku: si la frase va con el negocio** (`brand_style_fit`, `encaje-frases-v1`). La primera
  no sabe de quién es la frase, a propósito, y por eso no ve que «Para la merienda» no va con una ferretería ni que
  «Tu té mientras sanas» dice que un té cura. Esta recibe lo que el negocio vende y objeta la comida, el momento o el
  uso que no encaja, lo que hable de salud y las promesas. **Su objeción es final** para etiquetas, cinta y nombre:
  el código puede rechazar una frase, nunca rescatarla. Sin respuesta, la frase no se usa. No va en la primera
  llamada para que lo que escribió el dueño no le hable a quien decide qué es una afirmación.
- **Costo de las dos:** ~US$0,0004 cada una [H]; la segunda suma hasta 4 llamadas y ~US$0,0016 por ronda. Se aparta US$0,01 por candidata dentro de los US$0,50 y se anota antes de pedirla, así
  que nunca se pide dos veces.
- **Cómo se lee esa revisión en las rondas** (`brand_style_texts.unproven`; las piezas no lo usan y su revisión
  no cambia). Haiku llama `producto` a casi todo lo que describe. Una lista cerrada deja pasar lo que solo invita
  («Mírala de cerca») o solo habla de color sin decir cuál («Color hasta el borde»). Al revés, aunque Haiku la llame invitación, una
  frase solo lo es si todas sus palabras están en otra lista cerrada, la de invitar. Con cualquier otra palabra
  («Bien crujientes», «Preparado al momento», «Con miel») necesita el dato del dueño. La tercera lista es la de los momentos corrientes y lo que el negocio vende
  (`brand_style_moments`). Las tres solo evitan que el código rechace por su cuenta: si Haiku leyó un servicio, un monto,
  una condición o un resultado que el dueño no dijo, la frase cae igual. Examen gratis en `test_brand_style_phrases.py`, con cada tipo que Haiku podría dar; no mide a
  Haiku.
- **El nombre** no se dibuja en ninguna pieza, pero el dueño lo lee: pasa por el mismo control que las frases, código y
  Haiku. Se queda si solo dice cómo se ve, con palabras de una lista cerrada («Sol amarillo», «Noche morada»), o si lo prueba
  un dato del dueño. Un fondo crema se llama «crema», no «blanco», y uno oscuro es «Noche» con su color. Si falla, o si Haiku no contesta, el código le pone uno neutro sacado de sus colores, su fondo o su marco
  («Rojo y amarillo», «Azul con rayos»), distinto de los demás de la ronda y de los ya vistos (`brand_style_names`). Una
  propuesta nunca se pierde por su nombre. Así «Sin azúcar», «Dos x uno» o el nombre de otra marca no llegan al dueño, sin
  depender de una lista de marcas; el costo es que un nombre bonito y cierto como «Mantel claro» también se cambia.
- **Fotos (F3).** Solo del catálogo: nunca de redes. A pedido del dueño basta con 600 px de lado corto.
  La ronda automática pide 1.000 px y que alguien haya mirado la foto: recorte aprobado, o la lista
  `reviewed_photos` de quien la pide. El código no detecta textos ni caras sobre el producto.
  Si el dueño confirma fotos (`photo_ids`), la primera es la principal y no se usa ninguna otra; las
  rondas siguientes repiten las ya miradas mientras sigan en productos activos. Sin ninguna, solo
  sirven las que tienen recorte aprobado; si tampoco hay, se le pide que elija una
  (`MissingMinimum.choose_photo`). Una foto que nadie miró no se usa nunca.
- **Biblioteca.** Cada propuesta se compila con `LIBRARY_VERSION` y guarda esa versión. El control
  sobre la pieza dibujada (§2.3) descarta la candidata antes de que el dueño la vea.
- **Con estilo activo no hay ronda automática**: se niega al pedirla y otra vez antes de pagar.
- **Logo.** El de perfil se recorta al círculo que muestra la red; un cuadrado subido, solo si fuera del
  círculo no hay nada. Otro logo opaco exige la insignia (`on_badge`).
- **Horario.** No se guarda todavía, así que no se dibuja la pieza `hours`.
- **Rondas (F6).** Tres por marca, contando solo las que mostraron algo. **La cuarta se rechaza**: el
  cobro de una creación queda por conectar. Con cinco rondas pagadas y menos de tres con propuestas,
  la marca se detiene (`StyleOptions.paused`).
- **La tercera muestra es la historia de un producto** (`product_story`, biblioteca v3), con su precio, y no
  `story`. Sale con la composición de la primera muestra. Lleva la foto que ahí se ve más grande entera.
- **La receta `story` que elige la propuesta también se dibuja** antes de guardar el estilo, con la foto, el nombre del
  producto y el lugar del negocio. El dueño no la ve; si no pasa el control del dibujo, la propuesta se descarta, y
  `check_version` no guarda un estilo sin ella. Son cuatro dibujos por propuesta, de 60 s como máximo cada uno, para caber en
  el turno del trabajo (5 min).
- **La etiqueta de cada muestra va en `product.kicker`**, y la propuesta la escribe en `tone.tags` (la de la historia, en
  `story`). Si la muestra termina usando otro producto, va sin etiqueta: se escribió para el primero. Las composiciones
  `center` no tienen lugar para ella: ahí no se pide, no se paga su revisión y no se guarda. Lo mismo con la cinta de un
  estilo que no la dibuja.
- **Composición distinta en cada propuesta** (`prepare`). La biblioteca tiene tres recetas de producto: en la
  primera muestra se usan las tres antes de repetir una, y ninguna pareja de primera y segunda se repite. Si dos
  propuestas coinciden, la segunda toma otra receta en la que quepa su contenido. Es gratis y siempre da lo mismo con
  la misma respuesta.
- **Anton no se ofrece** y se rechaza como letra de titulares: el precio se dibuja con esa letra más junta
  (`-0,04 em`) y las cifras se tocan. Cambiar ese espacio movería los estilos que ya se usan. **Pendiente:** por la
  caja de cada cifra, otras familias quedan igual de juntas en sus pesos más gruesos (Fredoka, Barlow Condensed, Outfit, Montserrat); el
  arreglo de fondo es un espacio propio para las cifras en una versión nueva de la biblioteca.
- **Sin medir:** esta versión de la petición y estas reglas (`just eval-estilo-propuestas`).

### 2.11 El precio (pregunta 8, respondida el 2026-12-01)

- **`layer_still`:** sigue la regla del 2026-11-14 (línea de texto en la moneda del negocio, nunca
  pastilla ni botón).
- **`brand_still`:** el validador admite el **componente de precio propio del estilo** (banderín,
  etiqueta, sello) además de la línea (F1). El documento portado de Bianki se dibuja con su banderín.
- **El valor del precio siempre sale del catálogo** por un hueco; el modelo nunca lo escribe, y la
  regla B5 sigue (una pieza con precio nunca sale sin él).
- **Segunda moneda (F2):** solo si el negocio la cargó, mostrada como el dueño la escribió, nunca
  convertida con una tasa ni escrita por el modelo. Como el catálogo guarda un solo precio por
  producto [V], la línea «REF» de Bianki **no se dibuja** hasta que exista el segundo precio de
  referencia por producto *(nuestro: propuesta pendiente de diseño en m-25195544)*; el hueco queda vacío y el componente se
  dibuja sin ella.

## 3. Fuera de alcance

- Un editor libre para mover elementos a mano.
- Video: sus capas y efectos siguen ADR 50 y su épica; usarán los tokens más adelante.
- Publicar destacados por API (m-25017301).
- Generar el estilo en el Alta (S2).
- Compartir un estilo entre marcas o negocios (ADR 43: cada marca tiene el suyo).
- Recomponer piezas aprobadas o programadas al cambiar de estilo (no cambian: §2.7).
- Cualquier proveedor, modelo propio en el servidor o servidor más grande para el recorte
  (rechazado el 2026-11-30).
- Precios y planes. Qué consume creaciones lo decidió el fundador el 2026-12-01 (F6, F8).
- El arreglo de «foto reducida» de `layer_still` (m-25042572): el fundador decidió no hacerlo el
  2026-12-01 (F11; razón de la opción que eligió, en contra de la recomendación: ese camino se
  reemplaza).

## 4. Opciones consideradas

| Opción | Por qué no |
|---|---|
| Una columna `jsonb` en el kit de la marca, sobrescrita en cada cambio | Sin versiones no hay vuelta atrás (S4 es requisito duro) ni procedencia por pieza. |
| Versiones editables con un campo «vigente» en la misma fila | Una fila que se edita deja de probar qué se usó; dos «vigentes» por carrera. Puntero aparte + bitácora es más simple de razonar. |
| `brand_visual_systems` con clave `(system_id, version)` (propuesta del spike, §6) | Se adapta: id `uuid` + `parent_version_id` encaja con las FK compuestas de la casa; la idea (inmutable, puntero, propuestas guardadas) se mantiene. |
| La IA escribe la geometría (esquema libre v0) | No por calidad: en SISVIS-001 la geometría libre dio 3 de 3 válidas y ninguna se rompió en el render. Por **costo, tiempo y seguridad**: SISVIS-002 mostró rondas 68–90 % más baratas y más rápidas con el esquema restringido, y una geometría del equipo no deja que una propuesta mueva el precio fuera de su caja ni invada las zonas seguras. |
| Extender `layer_still` con los tokens de la marca | Sus 7 diseños son una foto + franja: no expresan fondo de marca, disco, etiqueta ni cinta. Tocarla además arriesga lo que está en producción para todos. |
| Recortar en cada pieza | El recorte es de la foto, no de la pieza: se pagaría y se aprobaría N veces. |
| Fuentes de Google bajadas por red en el render | Una dependencia externa en cada imagen y píxeles que pueden cambiar sin que cambie `engine_revision`. |
| Cargar Bianki con una migración de datos | Correría en cada entorno y metería datos de un cliente en la historia del esquema. |

## 5. Encaje con las reglas y los ADR firmados

- **ADR 24/31:** siete tablas nuevas en la misma Postgres, todas con RLS; `tenant_id` ≠ `brand_id`.
- **ADR 41:** rondas y recortes son trabajos de `creative_jobs`; nunca se paga dos veces.
- **ADR 49:** mismo pipeline de cuatro etapas; `brand_still` es una segunda plantilla en la etapa
  de composición; `piece_layers` sigue siendo la fuente de la composición; el candado de la Galería
  (ADR 49 §2.6) extendido a los assets del estilo y a los recortes; borrado en el orden de ADR 39.
- **ADR 50:** mismo patrón de biblioteca versionada en el repositorio.
- **Comprar lo genérico, construir el núcleo:** el recorte usa lo ya contratado (Seedream, Claude);
  el sistema de estilo y las recetas son núcleo nuestro.
- **Asistido:** el dueño elige el estilo, aprueba cada recorte y aprueba cada pieza.

## 6. Consecuencias

- Migraciones (las escribe backend-engineer, numeradas contra `origin/main`): las cinco tablas del
  estilo y `brand_style_asset_refs`; `product_media_cutouts`; el disparador de lápida de ADR 49 §2.6
  ampliado a estas referencias y a los recortes fijados; columnas nuevas de `piece_layers`; `kind` nuevos en
  `creative_jobs` (`brand_style_round`, `product_cutout`) con sus sujetos.
- `packages/render`: `brand_still` sale de la rama del spike al servicio con su manifiesto, su
  validación 422, su informe por pieza y las fuentes empaquetadas; una prueba de regresión compara
  los renders de Bianki con los originales (hoy es un script del spike). Ese PR dispara `render` /
  `node-render` + `docker-render` en CI.
- Segundo precio de referencia por producto para cumplir F2: *(nuestro)* propuesta **pendiente de
  diseño en m-25195544** (forma de guardarlo y migración por decidir allí); no es parte de lo firmado.
- `pricing_data/v11.json` (`main` está en v10): `per_product_cutout` y `brand_style_round` (con su
  tope).
- Lo que se mide antes de encender para todos se documenta en `docs/modelos-generativos/pruebas.md`
  (`qualify-measure`): 4 propuestas por ronda con Opus 5.5; la regla de clave con ~10 fotos nuevas
  (~US$0,45) antes de cerrar m-25042551.

## 7. Preguntas para el fundador

**Respondidas por el fundador el 2026-12-01** (ver «Decisiones del fundador (2026-12-01)»): 1, 2, 3,
5, 7, 8, 9 de la épica y A, B, C, D, E de este ADR. La 6 no la respondió él: *(nuestro)* se cierra con
nuestra lectura de §2.7 (cada pieza fija su versión y su recorte). Lo que sigue abierto vive en la épica
(`docs/epica-sistema-visual-marca.md`): si Facebook entra como red de origen. (La medición con
fotos de las redes se hizo el 2026-12-22 y cerró en la enmienda a F3.)

## 8. Qué lo reabriría

- `brand_still` pasa de 768 MB de pico (la mitad del límite) o de 10 s por imagen en producción.
- Una ronda cuesta más de US$0,50 o menos del 80 % de las candidatas pasa el validador y el render.
- En el primer mes, más de 1 de cada 10 recortes se rechaza por producto cambiado, o BytePlus
  publica un recorte propio (fecha de revisión del recorte: 2026-12-31).
- Una segunda marca portada necesita geometría que la biblioteca no expresa y no es Bianki: la
  biblioteca crece (`vN+1`) en vez de abrir más estilos con geometría propia.
- Las propuestas con fotos de las redes (sin catálogo) no salen publicables en la medición previa
  (F3): se revisa el mínimo con el fundador. **Ocurrió el 2026-12-22** (SISVIS-003: 1 de 3 negocios
  aprobó) y se cerró con la enmienda a F3.
- El encendido para todos a la vez (F10) muestra en su primera semana fallas que la verificación
  previa no vio: se revisa §2.6 con el fundador.
