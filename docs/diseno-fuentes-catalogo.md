# Diseño — Conectores, Sincronización, Sugerencias, Catálogo, Contenido y Galería

**Fecha:** 2026-12-25 · **Ticket:** m-25415520 · **Épica única:** [de Conectores a Contenido](epicas-conectores-a-contenido.md) (m-25414879) · **Decisión:** [ADR 53, propuesto](adr-53-fuentes-datos-catalogo.md) · **Estado:** `[PROPUESTO]` · Nada de esto está construido, salvo lo marcado «existe».
Código leído: `0a1a338f4` y, para el lector web, los caminos que crean productos y la Galería, `origin/main` en `15263e5e9`. `A/` = `packages/api/src/qualify_api/`.
Etiquetas: `[V]` comprobado en el código · `[INV]` viene del inventario previo, sin releer · `[SUPUESTO]` criterio nuestro · `[FUNDADOR]` respondido por el fundador el 2026-12-25.

**Relación con la [propuesta anterior](epica-sugerencias-sincronizacion.md).** Siguen valiendo la comparación de tres valores y los frenos de precio (su §5.4), la regla de retiros (su §5.3) y archivar en vez de borrar. El trabajo corre en `media-worker`. Aquí solo está lo que cambia; el resumen está en §1.4. Los códigos de historia (CAT, CON, SIN, SUG, CNT, GAL) son los de la [épica única](epicas-conectores-a-contenido.md), que también dice qué pasa con cada ticket anterior.

---

## 1. Mapa de conceptos

### 1.1 Dos palabras y seis bloques

| Palabra | Qué es | Ejemplos |
|---|---|---|
| **Pieza** | Cada cosa de la Galería que sirve de **referencia** para crear | Un producto, una foto, un video; un inmueble en la fase 2 |
| **Publicación** | Lo que se **crea** con piezas | Un post, un carrusel, una historia, un clip |

- `[A CONFIRMAR AL FIRMAR EL ADR 53]` Es nuestra lectura de lo que pidió el fundador: volver al concepto de pieza para lo que sirve de referencia.
- Qualify no es la tienda. Una pieza es la referencia vigente del negocio, no un inventario.
- Las fotos que están dentro de un producto son parte de esa pieza, no piezas aparte.
- **En pantalla el dueño ve el nombre de su tipo:** «Productos», «Fotos y videos». «Pieza» solo iría donde se mezclan tipos, y una heladería nunca ve inmuebles.
- **Hoy la app usa «pieza» para lo creado** («Volver a la pieza», `Qualify/promotion_vm.py:83`) `[V]`, y una regla vigente prohíbe esa palabra en el menú, los títulos y la Galería `[V]` (`docs/epica-ux-navegacion-experiencia.md:262` y `:516`). Orden: primero esos textos pasan a «publicación» (GAL-08); después, si se firma, se ajusta la regla.
- Las tablas y el código no se renombran: `piece_media_refs` o `piece_layers` siguen hablando de publicaciones.

| Módulo | Responsabilidad | Datos propios | No debe saber | Qué ofrece | Dónde vive |
|---|---|---|---|---|---|
| **Conectores** | Conectar y desconectar archivos y páginas, guardar el acceso y **cada cuánto se revisa**, decir el estado, entregar registros | `data_sources`, `data_source_reads` | Qué es un producto o un inmueble; quién usa los registros | `connect`, `set_cadence`, `pause`, `status`, `request_read`, `get_read`, `disconnect` | `A/sources/` (nuevo) |
| **Sincronización** | Qué datos usar de una fuente, para qué tipo, qué columna va a qué campo y en qué moneda; comparar | `catalog_syncs`, `catalog_sync_items` | Cómo ni cada cuánto se lee una fuente; su dirección ni su clave | `create_sync`, `preview`, `run`, `provenance(product_ids)` | `A/catalog_updates/sync.py` (nuevo) |
| **Sugerencias** | Proponer altas, cambios y bajas; aprobar, rechazar, cerrar | `catalog_suggestions` | De qué clase de fuente vino el dato | `list_open`, `approve`, `reject` | `A/catalog_updates/suggestions.py` (mismo paquete) |
| **Catálogo** | Única versión vigente de productos e inmuebles, su historial y **de dónde vino cada uno** | `brand_products`, `product_media`, `brand_product_categories` (existen); `catalog_changes` (nueva); `brand_property_details` (fase 2) | Que existen fuentes y sugerencias. Guarda el origen que le entregan, sin interpretarlo | Escribir: `CatalogService`. Leer: contrato `CatalogItem`. Aparte: `origin_of(piezas)` | `A/catalog/` (existe) |
| **Contenido** | Crear publicaciones con piezas vigentes y saber cuáles quedaron viejas | Sus publicaciones, y la referencia y la copia de lo que usó | Fuentes, sincronizaciones, sugerencias y el origen de cada pieza | — | `A/creative`, `A/planner` (existen) |
| **Galería** | La **biblioteca de piezas**: ver, buscar, descargar, saber de dónde vino cada una y dónde se usó | `business_media` y `gallery_jobs` (existen), con columnas nuevas de origen | Cómo se lee una fuente ni cómo se compara | Subir, cortar, quitar, `media_uses` (existen); filtros y origen (nuevos) | `A/catalog/business_media*.py` y la pantalla `/catalog` (existen) |

**Tablas nuevas del MVP: seis**: `data_sources`, `data_source_reads`, `catalog_syncs`, `catalog_sync_items`, `catalog_suggestions` y `catalog_changes`. Además, columnas en tablas que ya existen: `catalog_refs` en `content_drafts` (D7), cuatro de origen en `business_media` y una en `gallery_jobs` (D8). Fase 2: `brand_property_details` y la columna `kind`.

### 1.2 Límites que cambio, y por qué

**a) Conectores es un módulo aparte de `connections`; la pantalla sí puede ser la misma.**
- `social_connections` exige una app de Meta o TikTok (`platform_app_id` obligatorio), permisos otorgados, tipo de cuenta y, salvo WhatsApp, una página enlazada `[V]` (`A/connections/models.py:47-104`). Un Excel no tiene nada de eso: habría que volver opcionales columnas que hoy protegen los ADR 22 y 25.
- `connections` está dentro del grupo de módulos que ya se importan entre sí (`config` lo importa, `A/config.py:94`). Si importara el módulo nuevo se cerraría un ciclo y CI lo rechaza `[V]` (§2.2).
- Lo reutilizable (cifrado, candados) se importa en un solo sentido. El MVP ni lo necesita: un archivo y una página pública no guardan claves.

**b) Sincronización y Sugerencias: dos contratos, un solo paquete.** Tres cosas deben pasar en la misma transacción, o el dueño ve datos falsos:
1. Comparar y abrir, reemplazar o cerrar la sugerencia.
2. Rechazar y mover el valor conocido de la fuente; si no, la sugerencia vuelve en la siguiente lectura.
3. Aprobar un alta y guardar el vínculo entre la fila y el producto nuevo.

Dos módulos obligarían a compartir transacción (acoplamiento escondido) o a coordinar con mensajes (más partes sin beneficio). Se separan el día que otro productor, que no sea una sincronización, cree sugerencias. El nombre evita `catalog_sync`, que ya existe en `A/whatsapp/catalog_sync/` y hace otra cosa.

**c) El contrato de lectura no es solo para Contenido.** El menú de WhatsApp, las respuestas asistidas y los anuncios leen los mismos productos `[V]`. «Contenido» debe leerse como «todo el que consume el catálogo».

**d) La flecha Sugerencias → Catálogo no alcanza para horario, dirección ni pagos.** Esas sugerencias van a `A/business_info`, no al catálogo. Es un segundo destino, posterior al MVP (SUG-25). La tabla lo admite con `target`.

**e) «Un conector no conoce los tipos» tiene un caso difícil: la página web.** Un Excel trae columnas; una página no, y a la IA hay que decirle qué buscar. Se resuelve con el pedido de lectura: Sincronización manda la lista de campos con su descripción («área en metros cuadrados») y el conector la usa sin interpretarla. Así un tipo nuevo agrega campos, no código en el conector.

**f) La frecuencia es de la fuente, no de la sincronización.** Lo que se repite es la lectura, y una lectura sirve a todas las sincronizaciones de esa fuente. Además, el dueño la elige al conectar `[FUNDADOR]`, antes de decidir qué datos usar. Galería solo la muestra, con «Cambiar».

**g) La Galería es un bloque de la épica, no un módulo de código nuevo.** Las fotos y los videos ya viven en `A/catalog` `[V]`. La pantalla junta lo que cada módulo sabe: la pieza y su origen (`catalog`), si la fuente sigue conectada (`sources`) y qué lista sigue hoy (`catalog_updates`). Así `catalog` no mira hacia arriba.

**h) Las visitas de la página quedan fuera.** Siguen en su módulo y en sus pantallas, sin cambios (§7.1).

### 1.3 Lo que hoy no existe en el repositorio

- **No hay sincronización de la página web.** Lo que hay es el cargador del menú de WhatsApp: lee una página, una foto o un PDF **una vez**, con cita literal (`A/whatsapp/menus/import_ai.py`) `[V]`. Su botón «Agregar los marcados a la Galería» crea solo los productos de nombre nuevo y no cambia los que ya existen (`Qualify/whatsapp_menu_provider.py:754-813`) `[V]`.
- **No se sabe de dónde vino un producto.** Ese cargador conoce la clase y el nombre de la fuente mientras el dueño revisa (`Qualify/whatsapp_menu_state.py:2498`), pero no los pasa al crear, y `create_product` no tiene dónde recibirlos (`A/catalog/service.py:396`) `[V]`. Solo quedan quién y cuándo (`created_by`, `created_at`).
- **La dirección de la página ya está escrita en dos lugares, y ninguno lee nada:** `brand_business_info.website`, para imprimirla en publicaciones (`A/business_info/website.py:37`), y `brand_kits.ads_destination_url`, destino de los anuncios `[V]`.
- **No hay módulo de sugerencias.** «Qualify te sugiere», en Galería, se calcula al vuelo y no guarda nada `[INV]` (`Qualify/catalog_page.py`, cerca de 1689-1722). Ojo con el nombre: el botón del asistente ya se llama «Sugerencias» `[INV]` (`Qualify/ui/primitives.py:1722`).
- **Las sugerencias que ya se hicieron a mano para un cliente** no están en el código. «Migrarlas» es pasar su lista por el recorrido 1; sus datos no entran al repositorio, que es público.

### 1.4 Qué cambia en el diseño anterior

| En el diseño anterior | Ahora | Motivo |
|---|---|---|
| Un módulo `data_sources` | `sources` + `catalog_updates` | Separar acceso de uso |
| `catalog_sources` con dirección, pestaña, columnas y frecuencia | `data_sources` (acceso, estado, frecuencia) + `catalog_syncs` (pestaña, tipo, columnas, moneda, «es mi lista completa») | Una fuente alimenta varias sincronizaciones |
| `catalog_sync_runs` | `data_source_reads`: la lectura es de la fuente. La sincronización guarda cuál fue la última que procesó | Una lectura sirve a varias sincronizaciones; no hace falta otra tabla |
| `catalog_source_records` | `catalog_sync_items` | El vínculo depende de las columnas elegidas |
| Estados `obsolete`, `superseded`, `source_removed` | Un estado `closed` + motivo | Menos estados; el motivo se puede contar |
| «Ninguna vence por tiempo» | Vence a los 60 días sin confirmar `[SUPUESTO]`, con el reloj en pausa si la fuente falla | El pedido nuevo pide que puedan vencer |
| «Nada se cancela solo» al retirar | Lo programado se **detiene y se pregunta** `[FUNDADOR]` | Publicar algo que no se vende es peor que publicar tarde |
| Frecuencia por defecto en la web: semanal | Diaria | Revisar sin cambios cuesta US$ 0 (§3.6), y una baja pide 3 lecturas: con una semanal tardaría 3 semanas |
| Pantalla única «Tus datos al día» en Galería | Conectar: «Tus conexiones». Elegir datos y revisar: Galería | `[FUNDADOR]` |

**Tickets anteriores.** Algunos se conservan y otros se dividen o se mueven. La equivalencia, uno por uno, está en la [épica única](epicas-conectores-a-contenido.md).

---

## 2. Capas y dirección

### 2.1 Diagrama

```mermaid
flowchart LR
  subgraph S["1 · Conectores — sources"]
    Q["Cada cuánto<br/>lo elige el dueño"]
    X["Excel / CSV"]
    W["Página web"]
    R[("data_sources<br/>data_source_reads")]
    Q --> R
    X --> R
    W --> R
  end
  subgraph U["2 y 3 · catalog_updates"]
    Y["Sincronización<br/>catalog_syncs · catalog_sync_items"]
    G["Sugerencias<br/>catalog_suggestions"]
    Y --> G
  end
  subgraph C["4 y 6 · Catálogo y Galería — catalog"]
    P[("brand_products<br/>catalog_changes")]
    M[("business_media<br/>fotos y videos")]
    K["CatalogItem<br/>contrato de lectura"]
    D["De dónde vino<br/>solo para Galería"]
    P --> K
    P --> D
    M --> D
  end
  subgraph N["5 · Contenido y demás lectores"]
    T["creative · planner"]
    O["whatsapp · assisted · ads"]
  end
  R -- "lectura (contrato 1)" --> Y
  Y -- "precio permitido, con origen" --> P
  G -- "aprobación del dueño" --> P
  K -- "contrato 4" --> T
  K -- "contrato 4" --> O
  M -- "lectura de hoy" --> T
```

El diagrama muestra hacia dónde va **el dato**. En código, `catalog_updates` importa `sources` y `catalog`; ninguno de los dos lo importa a él. Contenido **pregunta** si algo cambió; nadie le avisa. No hace falta un bus de eventos.

### 2.2 Cómo se hace cumplir

Pasé dependencias hipotéticas por el detector que ya corre en CI (`packages/api/tests/test_module_cycles.py`), sin modificar el repositorio `[V]`:

| Dependencia | ¿La acepta el detector? |
|---|---|
| `catalog_updates` → `sources`, `catalog`, `business_info`, `tenancy` | Sí |
| `sources` → `tenancy`, `claude_tools`, `connections`, `whatsapp` | Sí |
| `catalog` → `sources` o `catalog_updates` | **No** |
| `creative` → `catalog_updates` | **No** |
| `connections` → `sources` | **No** |
| `whatsapp` → `sources`, si `sources` importa `tenancy` | **No** |

Es decir, **el detector actual ya impide que las capas de abajo miren hacia arriba**. No impide dos cosas, y para eso va una prueba nueva y corta, `test_catalog_layers.py`, con el estilo de las pruebas `*_sanctity.py` que ya existen:
1. `sources` no importa `catalog`, `catalog_updates`, `creative` ni `business_info`.
2. Nadie fuera de `catalog` consulta `brand_products`, salvo una lista de los 21 archivos de hoy que **solo puede achicarse** (§5).

**El bucle.** Corre en el contenedor de `media-worker`, que ya usa cola en Postgres con arriendo (`A/catalog/media_worker.py`) `[V]`. Como `catalog` no puede importar `sources`, los dos bucles se unen en un módulo de entrada que nadie importa (por ejemplo, `A/background_host.py`).

**El lector web.** Descargar y limpiar la página está dentro de WhatsApp (`import_ai.py:429-720`), y WhatsApp no puede importar `sources`. La parte sin IA pasa a un módulo suelto (`A/web_page.py`) que no importa nada de la app; el detector acepta que ambos lo usen `[V]`. Conserva intactas las protecciones de red que ya tiene.

---

## 3. Los cuatro contratos

Todos los datos son inventados. Los nombres en español son para leerlos aquí; en el código irán en inglés.

### 3.1 Lo que entrega un conector

«Esto leí, tal como estaba, y te digo si lo leí todo».

**Pedido** (de Sincronización a Conectores): qué parte y qué campos. Un Excel usa los nombres de las columnas; una página usa las descripciones.

```json
{ "fuente_id": "f-01", "parte": "Hoja1",
  "campos": [ {"nombre": "Producto"},
              {"nombre": "Precio", "descripcion": "precio de venta vigente", "moneda": "COP"} ],
  "lectura_anterior": {"huella": "sha256:71ab…", "completa": true, "version_lector": "tabla-1"} }
```

`lectura_anterior` es `null` la primera vez. Sin ella, el conector no puede decir `sin_cambios`: es uno de los huecos que mostró la prueba (§8.3).

**Entrega:**

```json
{
  "lectura_id": "l-208", "fuente_id": "f-01",
  "resultado": "ok", "completa": true, "motivo_incompleta": null, "reintentar_despues": null,
  "leida_en": "2026-12-20T09:14:00-05:00",
  "huella": "sha256:9f2c…", "version_lector": "tabla-1", "modelo": null,
  "registros": [
    { "lugar": "fila 2", "id_en_la_fuente": null, "evidencia": "exacta",
      "datos": {"Código": "A-01", "Producto": "Arepa de queso", "Precio": "12000"} }
  ],
  "errores": [ {"lugar": "fila 9", "campo": "Precio", "codigo": "formula_sin_valor"} ]
}
```

| Campo | Regla |
|---|---|
| `resultado` | `ok`, `sin_cambios`, `sin_acceso`, `no_encontrada`, `temporal`, `formato_no_valido` |
| `completa` | Obligatorio y sin valor por defecto. **Una lectura a medias es `ok` + `completa: false`**, con los registros que sí llegaron |
| `motivo_incompleta` | `tope_de_filas`, `texto_cortado`, `paginas_sin_leer` o `falla_intermedia` |
| `reintentar_despues` | Fecha y hora; solo con `temporal`. El conector espera como máximo 30 s por dentro `[SUPUESTO]`; más que eso lo agenda la cola |
| `huella` | Resume **lo que importa**, no el archivo entero (§3.6). `sin_cambios` repite el `completa` de la lectura anterior. Tras `falla_intermedia` **no se guarda**, o la lectura nunca se terminaría |
| `datos` | Texto sin interpretar. Pasar «12.000» a un número es de Sincronización, que conoce la moneda y el formato de la columna |
| `id_en_la_fuente` | Solo si la fuente lo trae (código o dirección del producto en la web). En un Excel lo decide el dueño al elegir columnas |
| `evidencia` | `exacta` (celda o dato estructurado) o `leida_por_ia`, con la cita. De esto depende que un precio pueda aplicarse solo |

**Qué se guarda.** Solo las columnas que alguna sincronización eligió, no el libro: puede traer costos, proveedores o datos de personas. También dónde se leyó, para que la procedencia no dependa de una dirección que cambie. Mientras el dueño elige columnas, el archivo espera en Postgres junto a la lectura pendiente (hasta 5 MB) y se borra al confirmar o a las 24 horas; no va a R2, donde nada se puede borrar durante 90 días. Si después se quiere otra columna de un archivo subido, se sube de nuevo. Las filas se conservan en las 3 últimas lecturas con cambios `[SUPUESTO]`.

**Futuro:** traer solo lo que cambió, avisos inmediatos de la fuente, fotos.

### 3.2 La configuración de una sincronización

«De esta fuente, usa esto, para esto».

```json
{
  "sincronizacion_id": "s-11", "fuente_id": "f-01", "parte": "Hoja1",
  "tipo": "producto",
  "columnas": {"codigo": "Código", "nombre": "Producto", "precio": "Precio", "categoria": "Grupo"},
  "moneda": "COP", "separador_decimal": ",",
  "es_lista_completa": true,
  "estado": "activa", "ultima_lectura_procesada": "l-208"
}
```

- Los campos posibles salen de una lista en `catalog`, por tipo: producto (nombre, precio, categoría, descripción) e inmueble (además operación, estado, área, habitaciones, baños, zona). Un tipo nuevo se agrega ahí.
- `moneda` es obligatoria. Se propone la de la mayoría de los precios actuales o, si no hay, la del negocio; el dueño la confirma con 3 ejemplos (§3.6).
- Una fuente sin sincronizaciones no se lee sola: no gasta hasta que el dueño elija datos en Galería.
- `es_lista_completa: false` significa que lo que falta **nunca** se propone como baja.
- Estados: `activa`, `pausada`, `revisar_columnas`, `sin_fuente`.

### 3.3 Una sugerencia

«Vi esta diferencia. ¿La aplico?».

```json
{
  "sugerencia_id": "g-77", "sincronizacion_id": "s-11", "destino": "producto",
  "clase": "cambio", "producto_id": "p-05", "campo": "nombre",
  "valor_visto_en_qualify": "Arepa queso", "valor_propuesto": "Arepa de queso",
  "evidencia": {"lectura_id": "l-208", "lugar": "fila 2", "tipo": "exacta"},
  "estado": "abierta", "motivo_cierre": null,
  "creada_en": "2026-12-20T09:14:05-05:00", "confirmada_en": "2026-12-20T09:14:05-05:00"
}
```

`clase`: `alta`, `cambio`, `baja`.

```mermaid
stateDiagram-v2
  [*] --> abierta
  abierta --> aplicada: el dueño aprueba y el valor no cambió
  abierta --> rechazada: «Dejar como está»
  abierta --> cerrada: deja de aplicar (con motivo)
  aplicada --> [*]
  rechazada --> [*]
  cerrada --> [*]
```

| Motivo de cierre | Cuándo | Quién lo dispara |
|---|---|---|
| `reemplazada` | La fuente trae otro valor para el mismo campo | Lectura que incluye ese registro |
| `ya_coincide` | La fuente y Qualify dicen lo mismo | Lectura, o una edición del dueño |
| `reaparecio` | Se proponía una baja y el producto volvió | Lectura que lo incluye |
| `producto_archivado` | El producto ya no se vende | Lo archivó el dueño |
| `inmueble_vendido` | Se marcó vendido o arrendado | El dueño, o aprobar esa sugerencia |
| `ya_no_esta_en_la_fuente` | Se proponía un alta y la fila desapareció | Solo una lectura **completa** |
| `vencida` | 60 días sin que una lectura la confirme `[SUPUESTO]` | Reloj |
| `fuente_desconectada` | El dueño quitó la fuente o la sincronización | El dueño |

Reglas:
- **Una lectura fallida no cierra nada.** Una parcial solo toca los registros que sí leyó, y nunca crea ni cierra por ausencia. Un **acceso revocado no es** `fuente_desconectada`: la sugerencia queda abierta con «No pudimos volver a revisar desde el 20 de diciembre».
- `sin_cambios` confirma las sugerencias abiertas de esa fuente. Un archivo que el dueño vuelve a subir siempre se compara.
- El reloj de `vencida` se detiene mientras la fuente esté con problemas. Vencer no mueve el valor conocido: si sigue siendo cierto, la próxima lectura la vuelve a proponer.
- Una sola abierta por producto y campo: índice único parcial en Postgres.
- Aplicada y rechazada son finales. Deshacer es otro cambio en el historial, no un estado.
- Al rechazar, el valor conocido avanza; no vuelve a aparecer hasta que la fuente diga otra cosa. Una baja rechazada solo vuelve si el producto reaparece y falta otra vez.
- No aprobar en lote altas y bajas juntas: son preguntas distintas.

### 3.4 Lo que recibe Contenido

«Esto es lo vigente. No importa de dónde vino». Dueño del contrato: `catalog`. Hoy el tipo equivalente (`ProductFacts`) está en el paquete creativo `[V]` (`packages/creative/src/qualify_creative/render/props.py:104`): se queda ahí como formato del render, y se arma a partir de este.

**Producto:**

```json
{
  "id": "p-05", "tipo": "producto", "nombre": "Arepa de queso",
  "descripcion": "Maíz blanco, queso costeño", "categoria": "Arepas",
  "precio": {"monto": "13000.00", "moneda": "COP", "texto": "$ 13.000"},
  "fotos": ["m-31"], "videos": [],
  "vigencia": "vigente", "atributos": null, "actualizado_en": "2026-12-22T08:00:00-05:00"
}
```

**Inmueble (fase 2):**

```json
{
  "id": "p-90", "tipo": "inmueble", "nombre": "Apartamento en El Prado",
  "descripcion": "Piso 4, con balcón", "categoria": "Apartamentos",
  "precio": {"monto": "420000000.00", "moneda": "COP", "texto": "$ 420.000.000"},
  "fotos": ["m-88"], "videos": [],
  "vigencia": "vigente",
  "atributos": {"operacion": "venta", "area_m2": 78, "habitaciones": 3, "banos": 2, "zona": "El Prado"},
  "actualizado_en": "2026-12-22T08:00:00-05:00"
}
```

- `vigencia`: `vigente` o `no_vigente`, con motivo (`archivado`, `vendido`, `arrendado`). Es lo único que Contenido necesita para saber si puede usarlo. «Reservado» queda para la fase 2.
- **No lleva** origen, fuente, sugerencias ni existencias. El origen lo piden aparte la ficha y el filtro de Galería (D8). Las existencias las usa WhatsApp por su propio camino.
- **Las otras piezas:** una foto o un video suelto se sigue leyendo por su identificador, como hoy (`A/creative/gallery_media.py`), también sin origen. No entra en `CatalogItem`: no tiene precio ni vigencia.
- Dos operaciones: listar lo vigente de una marca (con el tipo **obligatorio**, para que nadie reciba inmuebles sin pedirlos) y traer por identificador, vigente o no, para comparar publicaciones viejas.
- Son funciones de lectura sobre la sesión del llamador. Hoy `CatalogService` exige un almacén de archivos solo para leer `[V]` (`A/catalog/service.py:257`), y por eso varios módulos prefieren consultar la tabla.

### 3.5 Cómo se cumple cada regla

| Regla | Mecanismo |
|---|---|
| Agregar una fuente no toca lo de arriba | Entrega el contrato 3.1. Solo cambian `sources` y la tarjeta de conexión |
| Agregar un tipo no toca conectores | Tipo y campos viven en `catalog`; el conector recibe nombres y descripciones (§1.2 e) |
| Desconectar no borra | `data_sources.disconnected_at`; las sincronizaciones pasan a `sin_fuente`. No hay borrado en cascada hacia `brand_products` |
| Una fuente, varias sincronizaciones | `catalog_syncs.source_id`, sin restricción de unicidad |
| Un catálogo, varias fuentes | Único `(sync_id, clave)`: un producto puede tener un vínculo por sincronización. **Una sola** manda en el precio |
| De dónde vino la pieza | Fila «creado» de `catalog_changes` en productos; columnas de `business_media` en fotos y videos (D8) |
| Qué lista sigue hoy: fuente, ID externo, última vez visto | `catalog_sync_items` → `provenance(product_ids)`. La ficha la pide aparte; `CatalogItem` no la lleva |
| Procedencia: campos editados a mano | El último cambio de ese campo en `catalog_changes`. Sin historial, el campo es del dueño (todo lo de hoy se cargó sin registrarlo) |
| Lectura fallida o parcial no es baja | `completa` obligatorio; las ausencias solo suman con `ok` + `completa` + `es_lista_completa`; freno si falta más del 30 % (mínimo 5) `[SUPUESTO]` |
| Aislamiento por negocio | `tenant_id` + RLS forzada en cada tabla, llaves compuestas con `tenant_id`, puertas de `qualify_shared.db` |
| Repetir no duplica | Lectura: único `(source_id, request_key)`. Cambio: único `(origen_ref, product_id, campo)`. La cola es la propia fila de lectura, con arriendo |

### 3.6 Cada cuánto se revisa, y cuándo cuenta como cambio

**Lo elige el dueño al conectar `[FUNDADOR]`, de una lista cerrada:**

| Fuente | Opciones | Por defecto `[SUPUESTO]` |
|---|---|---|
| Página web y, después, enlaces | «Todos los días» · «Una vez a la semana» · «Solo cuando yo lo pida» | Todos los días |
| Archivo subido | «Recuérdame subirlo»: «Cada semana» · «Cada mes» · «No me recuerdes» | Cada mes |

- **Un archivo subido no puede volver a leerse solo.** Por eso su elección es un recordatorio dentro de la app: «Tu lista es del 3 de diciembre. ¿Cambió algo?». No se envía nada por fuera.
- No se ofrece «cada hora»: podría cambiar precios con pedidos abiertos.
- La frecuencia se cambia o se pausa cuando se quiera en «Tus conexiones». «Revisar ahora» funciona siempre, hasta 5 veces al día.

**Cómo corre.** `data_sources` guarda la frecuencia, la próxima revisión, la pausa, las fallas y el arriendo. Un segundo bucle en `media-worker` toma lo vencido con `SKIP LOCKED`, de madrugada en la hora del negocio y repartido entre negocios. Primero los archivos recién subidos: alguien espera.

| Freno | Valor `[SUPUESTO]` |
|---|---|
| Falla temporal | Reintenta a 1, 5, 15 y 60 min. A la quinta: «Necesita tu atención» y un intento al día. A los 14 días se pausa, con aviso |
| `sin_acceso` o `no_encontrada` dos veces seguidas | «Necesita tu atención»; no insiste |
| Gasto de IA | US$ 1 por negocio al mes, reservado **antes** de llamar |
| Nadie abre la app en 30 días | Fuera del MVP: no se encontró un registro general de uso. El tope de gasto lo limita |
| Por negocio | 3 fuentes, una lectura a la vez |

**La trampa de la huella.** Una página puede mostrar cada precio en pesos, en dólares («REF») y en bolívares. Los dos últimos se mueven con la tasa del día: si la huella mira la página entera, **todos los días parecen un cambio**, se paga una lectura con IA cada vez y nacen sugerencias falsas. Regla en dos pasos:

1. La página es idéntica a la anterior → `sin_cambios`.
2. Si no, se calcula sin IA la huella de **lo que importa**: el texto visible, donde los montos marcados en **otra** moneda y las líneas que solo dicen la tasa se cambian por una marca fija. Incluye los campos pedidos, la moneda y la versión del lector. Si es igual → `sin_cambios`, sin IA.

- El reemplazo es por monto, no por línea: el lector actual puede dejar las tres monedas en la misma línea `[V]` (`import_ai.py:585`, `_BLOCK_TAGS`).
- **Nunca se convierte entre monedas.** Si el precio aparece solo en otra, va un error `otra_moneda`. Un «$» solo, en una página con dos monedas, se pregunta.
- Hoy el lector no conoce «REF» ni permite elegir moneda `[V]` (`import_ai.py:830,839`). Hay que agregar ambas cosas.
- Dos seguros por si la limpieza oculta algo: antes de decir `sin_cambios` se comprueba, sin IA, que los últimos nombres y precios leídos sigan en la página; y se hace una lectura completa si pasaron 30 días sin una `[SUPUESTO]`.

**Prueba de aceptación:** con la misma página y solo la tasa distinta, 7 revisiones seguidas dan 7 `sin_cambios`, US$ 0 de IA y ninguna sugerencia. Si cambia un precio en pesos, se detecta en la siguiente.

### 3.7 «Tu página web» como fuente de productos

En «Tus listas y tu página», la página es una fuente más:

```text
Tu página web            minegocio.com/carta
  Productos y precios    Al día · todos los días      Cambiar
```

| Tema | Decisión | Motivo |
|---|---|---|
| Fuente | Una de tipo web en `data_sources`, por marca, con la frecuencia que elija el dueño | La dirección ya es un dato de la marca |
| Dirección | **Sin otra copia.** Se usa `brand_business_info.website`; la fuente guarda solo la ruta de la página de productos y un resumen de la dirección confirmada | Si el dueño cambia su página, se pausa y pregunta: «Cambiaste tu página. ¿Leemos los productos de la nueva?». Solo si la tienda vive en otra dirección se guarda esa: es otro dato |
| Cargador del menú de WhatsApp | Sigue igual para todos y comparte el lector. Al terminar ofrece «¿Reviso tu página cada tanto?» | Hoy lee una vez y se olvida de la página |
| Solo escribió su página | «¿Traemos tus productos de ahí?», con «Conectar» y «No, gracias» (se recuerda) | Nunca se conecta ni se lee sin ese toque |
| Destino de anuncios | No se toca | Puede ser otro a propósito |

**Una página que ya se usó para cargar productos** `[FUNDADOR]`. Es el caso del negocio piloto: según el fundador, sus productos salieron de su página. La carga fue única. Pasarla a este módulo es:

1. Conectar esa misma página como fuente, con revisión diaria por defecto y **en pausa**.
2. Enlazar los productos que ya existen, por nombre completo (D3). Lo parecido se pregunta. Lo que está en Qualify y no en la página queda a mano. Lo archivado no se toca ni se vuelve a crear.
3. El dueño ve en Galería qué se va a traer y hace la primera revisión, acompañado. **Esa lectura no cambia ninguna fila de productos**: solo propone.
4. Con su sí, se quita la pausa. Antes no se lee nada solo.
5. De dónde vinieron esos productos se anota al enlazar y solo si él lo confirma: queda «Tu página web», marcado como confirmado por el dueño. Nunca se deduce de la fecha ni del nombre (D8).

Se hace con un **comando por negocio**, con ensayo previo y repetible sin duplicar. No es una migración: es un dato de un cliente.

**Capas:** `sources` no importa `business_info`. La pantalla pasa la dirección; en el trabajo de fondo lo hace el módulo de entrada (§2.2).

---

## 4. Las ocho decisiones

D1, D4, D5 y D6 las respondió el fundador. D2, D3 y D7 son técnicas. En D8, el fundador pidió saber de dónde vino cada pieza; dónde se guarda es una decisión técnica.

### D1 · ¿Dónde vive Conectores? — *decidido* `[FUNDADOR]`

«Tus redes» (`/connections`) pasa a **«Tus conexiones»**, con dos partes que se distinguen por lo que logran:
- **«Tus redes»** — «Donde publicas y te escriben».
- **«Tus listas y tu página»** — «De donde salen tus productos y precios».

El código va aparte, en `A/sources` (§1.2 a). En Galería, el botón es **«Traer de una lista o de tu página»**. Sin fuentes, lleva a esa parte y vuelve al mismo paso: la ruta de regreso viaja como un valor de una lista cerrada, nunca como una dirección libre.

### D2 · ¿Producto e inmueble comparten tabla? — *técnica*

| Opción | Efecto en los 21 archivos que consultan `brand_products` | Otras tablas |
|---|---|---|
| **A. Misma tabla + `kind` + detalle 1:1** (elegida) | Todos verían inmuebles hasta filtrar por `kind`. Por eso primero pasan al contrato, que filtra en un solo lugar | Fotos, recortes, figuritas, variaciones y catálogo de WhatsApp sirven sin cambios |
| B. Una tabla por tipo | Ninguno cambia, y ninguno sirve para inmuebles: hay que duplicar cada camino de creación | 5 tablas apuntan a `brand_products` `[V]`: cada una necesitaría una segunda referencia y una regla de «una u otra» |
| C. Misma tabla + atributos en JSON | Como A | Sin validación: «3 habitaciones» y «tres» conviven; difícil filtrar por zona o estado |

**Recomendación: A.** La mayor parte de lo útil para un inmueble (foto, nombre, precio, publicación) ya existe para productos.

Efecto por grupo si `kind` llega **sin** el contrato, es decir, lo que se evita:

| Grupo | Archivos | Qué pasaría |
|---|---|---|
| Menú y pedidos de WhatsApp | `catalog.py`, `flow_endpoint.py`, `attachments.py`, `order_confirm.py`, `menus/report.py` | Un apartamento en el menú, con botón de pedir |
| Catálogo de Meta | `catalog_sync/store.py` | Se propondría subir inmuebles como artículos |
| Respuestas asistidas | `assisted/grounding.py` | Inmuebles vendidos citados como disponibles, si se marcaran sin archivar |
| Publicaciones y estilo | 9 de `creative/`, `referentes/brand_brief.py`, `business_info/stale.py` | Nombres de inmuebles en menús impresos y en el estilo de la marca |
| Pantallas | 3 de `Qualify/` | Inmuebles en selectores de productos |

El rol que atiende los mensajes de WhatsApp tiene permisos **por columna** en esta tabla `[V]` (migración 0059): la revisión que agregue `kind` debe darle esa columna.

### D3 · ¿Cómo se reconoce el mismo producto sin ID estable? — *técnica*

| Opción | Problema |
|---|---|
| A. Solo por posición en la lista | Se rompe al ordenar o insertar una fila |
| B. Parecido de nombres, automático | Une «Pan» con «Pan de queso» y cambia el precio equivocado |
| **C. Clave en orden, y pregunta si hay duda** (elegida) | Un cambio de nombre sin código pide una respuesta |

**Recomendación: C.** 1) la columna que el dueño marcó como código; 2) código o dirección del producto en la web; 3) nombre completo sin mayúsculas ni tildes, más la presentación. La importación del menú ya compara así, incluidos los archivados `[V]` (`Qualify/whatsapp_menu_provider.py:754-813`). Un parecido solo se **pregunta**: «¿Es el mismo producto con otro nombre?». Dos filas con la misma clave no cambian precios ni crean bajas. La primera vez, el dueño confirma los vínculos juntos.

### D4 · Si la fuente y la edición a mano no coinciden, ¿cuál gana? — *decidido* `[FUNDADOR]`

**Se pregunta una vez.** Por campo, manda quien lo escribió por última vez. Si fue el dueño, la lista **propone** y no aplica:
- **Aprueba** → ese precio sigue la lista, y los próximos cambios se aplican solos (si la evidencia es exacta, D5). Lo mismo vale para un producto nuevo que aprueba.
- **«Dejar como está»** → el precio sigue siendo suyo. No se vuelve a preguntar mientras la lista diga lo mismo; si trae otro valor, es una pregunta nueva.
- **Edita a mano después** → el campo vuelve a ser suyo.

**La primera sincronización no cambia ningún precio sola** `[FUNDADOR]`: hoy ningún producto tiene historial, así que todos los campos son del dueño.

Requisito: la ficha reenvía el precio que cargó aunque el dueño solo corrija la descripción `[V]` (`Qualify/catalog_provider.py:124-139`). Sin CAT-01, cada guardado revertiría un precio y además lo marcaría como del dueño.

### D5 · ¿Qué se aplica solo? — *decidido* `[FUNDADOR]`

| Dato | Qué pasa | Motivo |
|---|---|---|
| Precio de celda o dato estructurado, en un campo que ya sigue la lista | **Solo**, con aviso, deshacer y frenos | «Solo los precios» |
| Precio leído por IA en una página | **Se aprueba, hasta medirlo**; también si el campo ya sigue la fuente | El lector prueba que el número está en la página, no que sea el precio vigente `[V]` (`import_ai.py`, `_evidence_ok`) |
| Primer precio de un producto, salto > 30 % | Sugerencia | Frenos de la épica publicada, §5.4 `[SUPUESTO]` |
| Disponibilidad | Sugerencia | Los pedidos descuentan existencias `[V]` (`A/whatsapp/order_confirm.py:140`): un Excel de ayer las devolvería |
| Alta, baja, nombre | Sugerencia | Firmado: «todo lo demás necesita aprobación» |
| Descripción y categoría | Con un alta, siempre. En un producto que ya existe, sugerencia **solo si el dato es exacto** | La IA puede redactarlas distinto en cada lectura y crear preguntas falsas |

**Qué hay que medir para soltar el precio leído por IA** `[SUPUESTO]`: páginas reales de al menos 5 negocios y 200 precios, con promociones y varias monedas, 99 % o más de aciertos **y ningún precio equivocado que pase los frenos**. Se mide con `qualify-measure`, y decide el fundador. Si la página trae datos estructurados, su precio cuenta como exacto **solo si está en la moneda elegida**. Si ahí viene en otra, el precio sale del texto visible y se aprueba. El lector actual descarta esos datos `[V]` (`import_ai.py:585`).

### D6 · ¿Qué pasa con lo que ya usa ese producto? — *decidido* `[FUNDADOR]`: detenerla y preguntar

| | Cambia el precio | Se archiva o se vende |
|---|---|---|
| **Publicación sin programar** | Aviso (existe para precios impresos `[V]`, `A/business_info/stale.py:208-283`) | Aviso siempre, también sin precio impreso (nuevo) |
| **Publicación programada** | Aviso, y sale | **Se detiene** y se pregunta: publicar igual, cambiar o quitar |
| **Ya publicada** | Nada | Nada automático; se ofrece crear «Vendido» en la fase 2 |
| **Anuncio activo** | Aviso si es carrusel, que guarda el producto; en otros no se puede saber `[INV]` | Igual. Nunca se pausa solo |
| **Catálogo de WhatsApp en Meta** | Botón en el mismo aviso; lo sube una persona (ADR 48) | Igual |
| **Menú de WhatsApp y respuestas** | Usan lo nuevo de inmediato (leen en vivo) | Deja de ofrecerse |

Lo respondido cubre la publicación programada; las demás filas son propuesta nuestra.

**Cómo.** Hoy nada lo impide: quien publica no mira el catálogo `[V]` (`A/planner/publishable.py`, orden de revisiones). El mecanismo ya existe: si la publicación «no está lista», el evento sigue programado y no sale `[V]` (`A/planner/executor.py:282-284`). Solo falta un motivo nuevo.

Dos límites: solo sirve si la publicación sabe de qué producto habla (D7), y el aviso debe salir **al aprobar la baja**, no a la hora de publicar, porque un evento detenido también caduca. Si el dueño elige «Publicar igual» cuando ya pasó la hora, se le pide una nueva.

### D7 · ¿Qué guarda cada publicación de las piezas que usó? — *técnica*

| Opción | Problema |
|---|---|
| A. Solo la copia | No se sabe si sigue vigente |
| B. Solo la referencia | No se sabe qué se imprimió; la imagen ya no cambia |
| **C. Ambas** (elegida) | Hay que escribirlas en cada camino de creación |

**Recomendación: C**, que ya ocurre a medias `[V]`: las variaciones guardan producto, nombre y precio (`A/creative/models.py:1296-1305`), pero el pedido de la publicación guarda texto libre (`product_ref`, `:363`). Se completa con **una columna** en `content_drafts`, no una tabla: `catalog_refs`, una lista de `{producto_id, tipo, nombre, texto_precio, visto_en}`.
- Referencia → vigencia y «volver a crear con los datos de hoy».
- Copia → saber qué se imprimió y compararlo.
- Las publicaciones viejas sin referencia **no se adivinan** por el nombre: conservan el aviso actual.
- Las fotos y los videos ya tienen su propia referencia, `piece_media_refs` `[V]` (migración 0200). «¿Dónde se usó esta pieza?» junta las dos: fotos y videos ya se pueden consultar (`A/catalog/business_media_uses.py`); productos, cuando exista `catalog_refs` (GAL-01 y CNT-01).

### D8 · ¿Dónde se guarda de dónde vino cada pieza? — *pedido por el fundador; el lugar es técnico*

**Regla:** toda pieza guarda su origen **al crearse**, por cualquier camino. Sin origen no se crea.

**Son dos datos distintos.** *De dónde vino* se escribe al crear y no cambia. *Quién manda hoy en cada precio* (D4) cambia con cada edición. Un producto puede haber venido de una foto y seguir hoy una lista.

**Productos:**

| | A. Fila «creado» en `catalog_changes` (elegida) | B. Columnas en `brand_products` |
|---|---|---|
| Lectura común sin origen | Se cumple sola: es otra tabla | Los 21 archivos que consultan la tabla lo tendrían a mano |
| Filtrar por origen en Galería | Un cruce, con índice; una marca tiene decenas de productos | Directo |
| Desconectar la fuente | No se pierde: la fila copia nombre y dirección | Igual, si se copian |
| Lo antiguo | Sin fila = «no lo sabemos». Si el dueño lo dice, se agrega otra fila con quién y cuándo | Vacío; al llenarlo se confunde lo registrado con lo dicho después |
| Que nunca falte | Lo exigen la función y las pruebas, no la tabla | Tampoco puede exigirlo la tabla: lo antiguo está vacío |
| Costo | Ninguna tabla más: ya hacía falta para deshacer precios | Unas 6 columnas en una tabla muy leída |

**Elegida: A.** Solo pierde en el filtro, y ese costo es pequeño. Es un hecho con fecha y autor, y eso es lo que guarda un historial que solo se agrega.

```json
{ "producto_id": "p-05", "accion": "creado",
  "origen": {"clase": "pagina", "nombre": "minegocio.com", "direccion": "https://minegocio.com/carta",
             "fuente_id": null, "lugar": null, "version_lector": "web-1", "modelo": "modelo-x"},
  "quien": "u-02", "dicho_por_el_dueno": false, "cuando": "2026-12-20T09:14:00-05:00" }
```

- `create_product` recibe `origen` como dato **obligatorio, sin valor por defecto**, y escribe producto y fila en la misma transacción. Hoy es el único lugar de la app que crea productos `[V]` (`A/catalog/service.py:433`); una prueba impide que aparezca otro.
- Un solo «creado» por producto: índice único parcial. Estas filas no se borran con la limpieza de lecturas; por eso copian el nombre y la dirección en vez de apuntar a una lectura.
- La dirección se guarda sin lo que va después de «?»: puede traer datos de una persona.
- `clase` es texto que entrega quien crea; `catalog` no la interpreta. Así una fuente nueva no obliga a tocar el catálogo.

**Fotos y videos: columnas en `business_media`.** No tienen historial y casi todo su origen ya está ahí `[V]` (migración 0133): nombre del archivo, de qué video se cortó, trabajo que la procesó y fecha. Una tabla aparte partiría ese dato en dos.

| Falta | Se agrega |
|---|---|
| Clase de origen: archivo, estilo de la marca, generador o fuente | `origin_kind` |
| Referencia: versión del estilo, publicación o fuente | `origin_ref` |
| Si lo dijo el dueño después | `origin_stated_by_owner` |
| Quién la subió | `created_by`, también en `gallery_jobs`: un video se guarda más tarde, en segundo plano |

Las funciones que guardan fotos y videos también exigen el origen, sin valor por defecto.

Hoy, lo único que distingue una imagen del estilo de una foto propia es su título `[V]` (`A/catalog/business_media.py:101-104`). `origin_kind` lo dice con un dato. Una parte cortada copia el origen de su video, porque el original se borra.

**Caminos que crean piezas hoy `[V]`, y lo que debe decir cada uno:**

| Camino | Código | Origen |
|---|---|---|
| Ficha de Galería | `Qualify/catalog_provider.py:95` | A mano, y quién |
| Cargador del menú de WhatsApp | `Qualify/whatsapp_menu_provider.py:797` | Página (dirección), foto o PDF (nombre), con versión del lector y modelo |
| Elegir el estilo con un producto nuevo | `Qualify/brand_style_choice_provider.py:254` | A mano, y quién |
| Subir una foto o un video | `A/catalog/business_media.py:534` y `:600`; el video se guarda en `media_worker.py:1151` | Archivo (nombre), y quién |
| Cortar un video | `A/catalog/media_worker.py:977` | El del video original, y que es un corte |
| Cargar el estilo de la marca | `A/creative/brand_style_load.py:413` | Estilo, y su versión |
| Aprobar un alta (nuevo) | `A/catalog_updates` | La fuente conectada, y el lugar |

**Lo que ve el dueño.** La ficha dice «De dónde vino», con enlace a la fuente si sigue conectada, y se puede filtrar (GAL-05). Desconectar no lo borra.

**Lo ya cargado** dice «No lo sabemos: se cargó antes de guardar el origen», junto a lo que sí está registrado (fecha; quién, en productos; archivo o corte, en fotos y videos). No se rellena por fecha ni por nombre. El dueño puede decirlo, y queda como dicho por él.

---

## 5. Quién lee `brand_products` y cómo migrar

### 5.1 Recuento propio

25 archivos (sin pruebas) nombran el modelo o la tabla; 4 están en `catalog/`. Quedan **21 que la consultan por su cuenta** `[V]`: 18 en la API y 3 en `Qualify/`. Es un conteo por búsqueda de texto y lectura de cada consulta.

**Correcciones al inventario previo:** `creative/brand_style.py`, `creative/product_sticker_ai.py` y `http/public_catalog_media_routes.py` solo consultan `product_media`. Y `Qualify/whatsapp_menu_provider.py:288` sí consulta la tabla directamente, además de usar el servicio.

**Pasan al contrato (16):**

| Grupo | Archivo y línea | Qué usa |
|---|---|---|
| L1 · Textos | `assisted/grounding.py:237` · `referentes/brand_brief.py:112` · `creative/character_line_ai.py:836` · `creative/brand_style_load.py:248` · `creative/image_pipeline/style_context.py:116,128` | Nombre, precio, categoría |
| L2 · Publicaciones | `creative/layer_store.py:149,159,218` · `creative/brand_style_samples.py:501` · `creative/gallery_media.py:178` · `business_info/stale.py:244` | Precio impreso, menú, comparación |
| L3 · Pantallas | `Qualify/brand_style_choice_provider.py:120` · `Qualify/catalog_whatsapp_provider.py:183` · `Qualify/whatsapp_menu_provider.py:288` | Selectores y vista previa |
| L4 · WhatsApp | `whatsapp/catalog.py:133,203,246` · `whatsapp/flow_endpoint.py:217` · `whatsapp/attachments.py:1228` · `whatsapp/menus/report.py:254` | Menú, pedidos, existencias |

**Se quedan (5), con motivo:**

| Archivo | Motivo |
|---|---|
| `whatsapp/order_confirm.py:83,140` | Bloquea la fila y descuenta existencias en la misma transacción del pedido. No pasa a una lectura, pero la **escritura** debe pasar a una función de `catalog`: es la única que hoy ocurre fuera |
| `whatsapp/catalog_sync/store.py:132` | Cruza productos con el estado de cada artículo en Meta. Debe filtrar por tipo |
| `creative/product_cutouts.py:923,971` | Bloquea la foto mientras la recorta |
| `creative/product_stickers.py:998` | Igual, con la figurita |
| `creative/media_refs.py:97` | Resuelve una foto, no un producto |

Dos matices:
- `style_context.py` y `brand_style_load.py` hoy incluyen productos archivados. Al pasar, o se conserva (pidiéndolos) o se corrige **a propósito y en un cambio aparte**, no de paso.
- L4 usa existencias, que no están en el contrato de Contenido: necesita su propia función en `catalog`. Y una parte corre con el rol de WhatsApp, de permisos por columna: la función no puede leer columnas que ese rol no tiene.

Ya usan el servicio o la lectura común: anuncios, plan mensual, variaciones y escenas `[V]`; `Qualify/parts_start_provider.py` y `Qualify/creative_provider.py` también `[V]`.

### 5.2 Pasos

Cada paso es un PR que se puede publicar y revertir solo.

| Paso | Qué cambia | Cómo se comprueba | Cómo se revierte |
|---|---|---|---|
| P0 | `CatalogItem` y sus dos lecturas, sin usarlas. Prueba de capas con la lista de 21 | Mismo resultado que `products_for` con los mismos datos | Quitar el código |
| P1 | Precio con control de «valor visto» (CAT-01); `catalog_changes` (CAT-02); **origen obligatorio al crear**, en productos, fotos y videos (CAT-09); existencias por `catalog` (CAT-04) | Editar solo la descripción no toca el precio. Cada camino de D8 deja su origen | La tabla y las columnas quedan sin usar |
| P2 | L1 | Mismo texto de contexto antes y después | Un archivo a la vez |
| P3 | L2 y `catalog_refs` en publicaciones nuevas | Mismo resultado en las publicaciones con datos | Columna opcional: se ignora |
| P4 | L3 | Mismos selectores | Un archivo a la vez |
| P5 | L4, con el rol de WhatsApp | Prueba con base local y ese rol | Un archivo a la vez |
| P6 | `kind`, con `producto` por defecto, y `brand_property_details` | La lista de permitidos quedó en 5 y todos filtran | Quitar la columna si no hay inmuebles |

**La migración no frena el MVP.** Excel y web escriben en la misma tabla de siempre y los 21 lectores ven el cambio sin tocarlos. **Sí frena inmuebles:** P6 no empieza hasta terminar P2–P5. Es la razón técnica más fuerte para dejarlos en la fase 2.

---

## 6. Los tres recorridos

### 6.1 Tienda de comida

| # | El dueño | Por dentro |
|---|---|---|
| 1 | En Galería toca «Traer de una lista o de tu página» | No hay fuentes: va a «Tus listas y tu página», con regreso al mismo paso |
| 2 | Sube su Excel y elige cuándo recordárselo («Cada mes») | `sources` crea la fuente, guarda la frecuencia y pide la primera lectura; `media-worker` la procesa |
| 3 | Vuelve a Galería y ve su lista | `catalog_updates` muestra las columnas y propone cuál es cuál |
| 4 | Elige nombre, precio y grupo; confirma la moneda con 3 productos de ejemplo y «es mi lista completa» | Se crea la sincronización |
| 5 | Revisa: «8 ya están, 4 nuevos, 2 con otro precio, 1 no aparece» | Vínculos por clave (D3); todo como sugerencia, porque esos campos son del dueño (D4) |
| 6 | Aprueba precios y nuevos; al que no aparece le dice «Dejar como está» (hasta la entrega 4 solo se informa) | `CatalogService` escribe; cada producto nuevo guarda que vino de «Lista de precios», con la fila (D8). El rechazo no vuelve mientras la lista siga igual |
| 7 | La semana siguiente sube la lista con la arepa de $ 12.000 a $ 13.000 | El precio ya sigue la lista y sube 8 %: se aplica solo |
| 8 | Lee «Actualizamos 1 precio desde tu lista. Ver · Deshacer» | Aviso por lectura |
| 9 | Crea un post de la arepa | Contenido recibe `CatalogItem` con $ 13.000 y guarda la referencia y la copia. No sabe que hubo un Excel |

**Si conecta su página en vez de un archivo**, cambian tres pasos: en el 2 confirma la dirección que ya escribió y elige «Todos los días»; en el 4 no hay columnas, solo qué datos traer y la moneda; en el 7 el precio nuevo **se propone**, no se aplica, hasta medir la lectura con IA.

### 6.2 Inmobiliaria (fase 2)

1. Conecta su página. En Galería elige tipo «Inmueble»; solo lo ve si su negocio es inmobiliario.
2. Sincronización pide los campos del inmueble; el conector los busca sin saber qué son.
3. Aprueba los que quiere: entran como productos con `kind = inmueble` y su detalle.
4. Programa una publicación del apartamento de El Prado.
5. Se vende. Hay dos caminos:
   - **Lo marca él.** La vigencia cambia al instante. Se cierran sus sugerencias abiertas con `inmueble_vendido`.
   - **Desaparece de la página.** Solo tras lecturas completas seguidas `[SUPUESTO: 3]` se pregunta «¿Se vendió o lo quitaste?». La página no prueba la venta, así que no se marca solo. **Hasta que responda, la publicación sigue programada**; por eso la pregunta debe ir también en «Tu semana».
6. La publicación queda detenida: «Este inmueble ya no está disponible. No la publicaremos hasta que decidas».

El lector actual no distingue «vendido» y descarta montos de 1.000 millones o más `[V]` (`import_ai.py`, `parse_amount`): ambas cosas se corrigen antes de esta fase.

### 6.3 Errores

| Caso | Conectores entrega | Sincronización hace | El dueño ve |
|---|---|---|---|
| El archivo cambia de columnas | `ok`, completa. **No es un error del conector** | Falta «Precio»: pasa a `revisar_columnas`. No compara nada | «Tu lista ya no tiene la columna Precio. ¿Cuál la reemplaza?» |
| La web no responde | `temporal` | Nada. Reintenta con espera creciente | Nada las primeras veces; a la quinta falla (§3.6), «No pudimos revisar tu página desde el lunes. Tus productos siguen igual» |
| Solo cambió la tasa del día | `sin_cambios` (§3.6) | Nada | Nada |
| El precio aparece solo en otra moneda | Error `otra_moneda` en ese campo | No propone precio | «Este producto solo tiene precio en dólares en tu página» |
| Cambia la dirección de su página | — | Fuente en pausa | «Cambiaste tu página. ¿Leemos los productos de la nueva?» |
| La página responde, pero con otra cosa (aviso, verificación) | `ok` o parcial, con muy pocos registros | Freno de baja masiva: no aplica nada, tampoco precios | «En tu página encontramos 3 de 40 productos. ¿Los quitaste?» |
| Se revoca el acceso (fase 2) | `sin_acceso` | Sugerencias abiertas, reloj detenido, productos iguales | «Perdimos el acceso a tu hoja. Vuelve a conectarla» |
| El dueño desconecta | — | `sin_fuente`; sugerencias cerradas con `fuente_desconectada` | «Tus productos se quedan. Ya no se actualizarán solos». La ficha sigue diciendo de dónde vinieron |

---

## 7. Alcance y orden

### 7.1 MVP contra fase 2

| Tema | Dónde queda | Motivo |
|---|---|---|
| Frecuencia al conectar | **MVP** `[FUNDADOR]` | Vale desde la primera conexión: recordatorio en archivos, revisión sola en la página |
| Excel/CSV subido | **MVP, primera fuente** | Exacto y sin IA: prueba el motor sin dudas sobre la lectura |
| Página web, revisada sola | **MVP** `[FUNDADOR]` | Hay que enseñarle al lector a decir si leyó todo, qué moneda usar y qué ignorar; hoy corta en 12.000 caracteres y 50 productos `[V]` (`import_ai.py:159,190`) |
| La página que ya se usó para cargar productos | **MVP** `[FUNDADOR]` | Se conecta como fuente, se enlazan los productos y queda a diario, en pausa hasta la primera revisión (§3.7) |
| De dónde vino cada pieza | **MVP, entrega 0** `[FUNDADOR]` | Cada producto creado antes de guardarlo es un origen que ya no se recupera |
| Precio automático | **MVP** | Necesita historial y un campo que ya siga la lista |
| Detener lo programado | **MVP** `[FUNDADOR]` | Desde que se aprueban bajas, puede salir algo que ya no se vende |
| Enlace de Google o de Excel | **Lo primero después** | Reutiliza el bucle y trae precios exactos, pero la clave de Google contra una hoja compartida por enlace no está probada |
| Galería: dónde se usó, descargar, buscar | **En paralelo, fuera del MVP** | Mejora la biblioteca y no frena las listas. Etiquetas con IA y colecciones, sin fecha |
| Visitas de la página | **Fuera** | Se quedan en su módulo y en sus pantallas. Hallazgo aparte: la pantalla promete actualizarse sola a diario y solo lee cuando alguien la abre (`Qualify/clarity_vm.py:77`) `[V]` |
| Enlaces que vencen, versiones, derechos, roles y portal de marca | **Fuera** | Siguen fuera, como en el borrador de la biblioteca |
| Inmuebles | **Fase 2** | Hoy ningún negocio activo es una inmobiliaria, y exige terminar P2–P5 |

Lo que **sí** entra desde el inicio para no rehacer: `tipo` en la sincronización (solo «producto»), el pedido con descripciones y la separación entre fuente y sincronización.

### 7.2 Entregas

| # | Entrega | Lo que gana el dueño | Contiene |
|---|---|---|---|
| 0 | **Mis precios con historial, y de dónde vino cada cosa** | Ve quién cambió un precio, lo deshace y sabe de dónde vino cada pieza nueva | P0, P1. CAT-01, 02, 09, 03, 04 |
| 1 | **Todo lo conectado en un lugar, y una Galería más útil** | Ve dónde se usó cada cosa y se la descarga | «Tus conexiones» con dos partes. CON-01; GAL-01 a 04 |
| 2 | **Subo mi Excel** | Pone al día su catálogo en una revisión | `sources` con archivo y recordatorio, el bucle de lecturas, sincronización, sugerencias. CON-04 a 06, SIN-01 a 03, SUG-20 y 21 |
| 3 | **Lo vuelvo a subir y casi no hago nada** | Precios que se aplican solos, con aviso y deshacer | Propiedad por campo, frenos, vencimiento. SIN-04 y 05, SUG-23 y 24; GAL-08 |
| 4 | **Nada sale con algo que ya no vendo** | Publicaciones detenidas y una pregunta clara | `catalog_refs`, motivo nuevo, P2–P3 y los retiros que propone una lista. CNT-01 a 06, SUG-22; GAL-05 |
| 5 | **Mi página se revisa sola** | Se entera de los cambios sin acordarse | Lector con «leí todo», moneda y huella; frecuencia; la página del negocio piloto. CON-07 a 12, SIN-06 |
| 6 | **Mi enlace de Google o de Excel**, y mis datos del negocio al día | Lo mismo, con precios exactos | CON-13 a 15, SUG-25 |
| 7 | **Mis inmuebles** | Ficha y estado | P4–P6. CAT-05 a 08, CON-16, SIN-07 y 08, CNT-07 |
| 8 | Hoja privada; después Shopify | — | Solo tras la prueba con cuentas reales. CON-17 |

Sin entrega fija: GAL-06 (etiquetas propuestas por IA) y GAL-07 (colecciones).

**MVP = entregas 0 a 5, sin las historias GAL**, que van en paralelo. Las tres primeras: CAT-01, CAT-02 y CAT-09. La 1 puede ir en paralelo con la 0, y la 4 con la 3. La 4 va antes que la 5: la página propondrá bajas sin que nadie esté mirando. Los retiros llegan en la 4, no en la 2: nadie aprueba uno antes de que Qualify sepa detener lo programado. El orden de la 6 a la 8 es recomendación nuestra: el fundador no lo respondió.

### 7.3 Costo y volumen

- Excel y página sin cambios: US$ 0. Página con cambios: US$ 0,02–0,045 por lectura, peor caso 0,30 (estimado, **sin medir**).
- Página revisada a diario con 4 cambios al mes: unos US$ 0,08–0,18 por negocio al mes. **Sin la regla de la huella serían 30 lecturas: US$ 0,60–1,35**, por encima del tope de US$ 1 `[SUPUESTO]`.
- 1.000 negocios a diario son 365.000 lecturas al año, casi todas `sin_cambios`; esas filas se borran a los 90 días `[SUPUESTO]`. Postgres alcanza. El origen suma una fila por producto creado: no pesa.
- Sin servicio nuevo: corre en `media-worker`. **Falta medir** la memoria de abrir un Excel junto a un video en el servidor de unos 4 GB.
- Sin proveedor nuevo en el MVP. Sí dos librerías de Python (`openpyxl` y `defusedxml`) que hoy no están instaladas.

---

## 8. Riesgos, supuestos y prueba de conectores

### 8.1 Riesgos

| Riesgo | Mitigación |
|---|---|
| Un guardado de la ficha pisa un precio automático | CAT-01 antes que nada |
| Un camino nuevo crea piezas sin decir de dónde vinieron | Dato obligatorio en `create_product` y una prueba por camino (D8) |
| Una lista mal subida archiva medio catálogo | Lista completa declarada, freno del 30 %, aprobación y archivar en vez de borrar |
| Excel hostil o enorme | Topes de tamaño, filas y tamaño descomprimido; lectura fuera de la petición |
| Datos de terceros dentro del archivo | Guardar solo las columnas elegidas |
| La tasa del día parece un cambio | Huella de lo que importa y su prueba de aceptación (§3.6) |
| La limpieza de la huella oculta un cambio real | Comprobación literal de lo último leído y lectura completa cada 30 días |
| Detener de más y que el dueño no publique | Avisar al aprobar la baja y ofrecer «Publicar igual» |
| Los nombres confunden | «Tus redes» y «Tus listas y tu página»; no usar «Sugerencias» ni «pieza» para dos cosas |
| Las 21 consultas siguen creciendo | Prueba que solo deja achicar la lista |

### 8.2 Supuestos por confirmar

30 % de freno y mínimo de 5; 60 días de vencimiento; 3 lecturas para una baja en la web; 3 lecturas guardadas; diaria en la web y mensual en archivos; los frenos de §3.6; lectura completa cada 30 días; un dueño declara bien si su lista es completa. Casi todos son valores en un solo lugar, fáciles de cambiar.

### 8.3 Prueba de conectores: resultado simulado y lo que falta

Python propio y Corsair corrieron la misma lista **solo con un Google simulado**, 3 veces cada uno. **No se ha elegido herramienta.**

| # | Prueba | Pasa si | Python propio | Corsair con adaptador |
|---|---|---|---|---|
| T1 | Dos clientes, 50 lecturas cruzadas | Nada de uno aparece en el otro, ni en errores ni en registros | Pasa | Pasa |
| T2 | Cambia un precio | Llega el valor nuevo y la huella cambia | Pasa | Pasa |
| T3 | Se borra una fila | `ok` + `completa`, sin esa fila | Pasa | Pasa |
| T4 | Se revoca el acceso | `sin_acceso`; ninguna sugerencia se cierra ni vence | Pasa, simulado | Pasa, simulado |
| T5a | Google responde algo que no es la hoja, con código 200 | **Nunca `ok`** (obligatorio) | Pasa | Pasa |
| T5b | Lo mismo | Se clasifica `formato_no_valido` | Pasa | **Falla:** dice `temporal` si la respuesta llega cortada |
| T6 | Falla en medio de una hoja larga | `ok` + `completa: false` + `falla_intermedia` | Pasa | Pasa |
| T7 | Límite de uso o caída | `temporal` + `reintentar_despues`; sin duplicar | Pasa | Pasa |
| T8 | Nada cambió, con `lectura_anterior` | `sin_cambios` | Pasa | Pasa |
| T9 | Columna renombrada | `ok`; el conector no opina | Pasa | Pasa |
| T10 | Cambiar una herramienta por la otra | Cero cambios fuera de `A/sources/` | Pasa | Pasa |
| T11 | Permisos pedidos | Solo el archivo elegido | **Sin probar** | **Sin probar**; por defecto pide todo el Drive |
| T12 | Memoria tras 200 lecturas | Se mide; ningún proceso nuevo sin decisión del fundador | 19–24 MB en un proceso suelto | 225–273 MB en un proceso Node **nuevo** |

- **T5 se parte en dos.** Lo grave, dar por buena una respuesta que no lo es, no ocurrió. La clasificación sigue siendo un requisito, porque `temporal` hace reintentar algo que no se arregla solo. El freno de cinco fallas (§3.6) limita el daño, no lo excusa.
- **T12 es una puerta, no una nota:** quien necesite un proceso nuevo no pasa hasta que el fundador lo apruebe.
- Corsair **sin** adaptador falla T2, T3, T5, T6, T7 y T8.
- **Los tres huecos del contrato** que mostró la prueba quedaron resueltos en §3.1: lectura anterior, lectura a medias y espera.
- **Lectura del resultado:** el MVP no necesita permisos de terceros, así que Excel y web van en Python propio. Para hojas privadas, lo simulado se inclina a Python, pero no decide: a Python le falta guardar permisos cifrados, el inicio de sesión con Google y la renovación, que es justo lo que Corsair ahorra.
- **Falta con cuentas reales:** T4, T11, renovación pasados 7 días y lecturas simultáneas. También el costo de memoria dentro de `media-worker`. Excel y web no entraron en esta prueba.

T1–T9 quedan como pruebas del contrato que cualquier conector debe pasar, también los de Excel y web.

### 8.4 Lo que no pude comprobar

- Nada se ejecutó contra una base de datos ni contra servicios externos.
- Que ningún negocio activo sea una inmobiliaria viene del pedido; no lo medí. Tampoco cuántos negocios escribieron su página sin conectarla.
- Solo se revisó una página real. No sabemos cuántas traen datos estructurados ni en qué moneda.
- No encontré un registro general de cuándo un negocio abrió la app por última vez. Por eso la pausa de 30 días queda fuera del MVP.
- De qué fuente vino cada producto ya cargado no se puede saber: no quedó registrado.
- No revisé si todos los caminos que crean una publicación conocen el producto. Es el primer paso de la entrega 4.
- No confirmé qué rol usa cada consulta de `whatsapp/menus/report.py` y `whatsapp/catalog.py`; hay que hacerlo en P5.
- El costo de la lectura web y la memoria en `media-worker` son estimados.
