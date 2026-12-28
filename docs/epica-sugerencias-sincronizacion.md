# Épica — Sugerencias y sincronización de datos

**Fecha:** 2026-12-25 · **Estado:** `[propuesta, sin construir]` · **Meegle:** épica [m-25414879](https://project.larksuite.com/5h2wsx/story/detail/25414879), documento [m-25414880](https://project.larksuite.com/5h2wsx/issue/detail/25414880)
**Pedido del fundador (2026-12-25):** que las sugerencias de actualización del catálogo y de los datos del negocio vivan en un módulo de la app; que el dueño active una revisión periódica y elija cada cuánto; que las fuentes no sean solo la página web; y que una sugerencia se cierre sola cuando deja de aplicar. Pidió además evaluar Corsair y otras herramientas de conectores.
**Fuentes:** código leído en `main` (`14142e9ee`), documentos del repo y documentación oficial de cada proveedor leída el 2026-12-25 (enlaces junto a cada dato y en §17). No se probó ninguna herramienta ni ninguna hoja real.

**Marcas.** `[V]` leído en el código o en la página oficial · `[NV]` no verificado · `[SUPUESTO]` número o hecho nuestro sin evidencia, reunidos en §15.2. ✅ existe hoy · ❌ no existe. Lo que dice «se propone» no está construido.

> **Actualizado el 2026-12-25 (m-25415520).** Todo sigue en **una sola épica** (m-25414879), que ahora incluye la Galería. **Mandan ahora:** el [diseño](diseno-fuentes-catalogo.md), el [ADR 53, propuesto](adr-53-fuentes-datos-catalogo.md) y la [épica única, de Conectores a Contenido](epicas-conectores-a-contenido.md), con el alcance y el orden de entregas vigentes. **Aquí quedan reemplazados:** el alcance (§9), las pantallas (§6), las historias (§14) y el arranque (§16). Siguen valiendo la evidencia, las reglas de comparación y los frenos (§5), el inventario y la comparación de conectores (§10–§13) y las fuentes (§17), salvo donde el diseño nuevo diga otra cosa.

---

## 0. Resumen en cinco líneas

1. **Hoy Qualify lee la página del negocio una sola vez y a mano.** Crea productos nuevos y nunca cambia uno existente. No hay revisión periódica, ni lista de sugerencias, ni historial, ni deshacer.
2. **Se propone un motor propio** dentro de Qualify: lee una fuente (página web, Excel subido, hoja de Google por enlace o archivo en una dirección web), la compara con el catálogo y deja los cambios para revisar.
3. **Solo los precios se aplican solos**, con aviso, frenos y deshacer. Todo lo demás lo aprueba el dueño. Una lectura fallida o incompleta nunca se interpreta como «quitaron los productos».
4. **La primera versión son cuatro entregas**: Excel subido, enlaces, página web e inmuebles. No necesita ninguna herramienta de conectores. Esa elección espera la historia SUG-00, que **va por la mitad**: Corsair ya se probó con un Google simulado (§12.6); falta probar con cuentas reales y con un rival.
5. **Ningún cliente ha pedido esto todavía.** Hay un caso real que lo justifica (§2.1).

---

## 1. Qué existe hoy y qué se propone

`A` abrevia `packages/api/src/qualify_api`.

| Pieza | Hoy | Dónde | Qué se propone |
|---|---|---|---|
| Leer la página, una foto o un PDF del menú con IA | ✅ Una vez, a mano, desde el menú de WhatsApp | `A/whatsapp/menus/import_ai.py:709` (leer), `:1331` (proponer) | Reutilizar ese lector (SUG-09) |
| Crear productos desde esa lectura | ✅ Solo nuevos, comparando el nombre, también con los archivados | `Qualify/whatsapp_menu_provider.py:754-813` | Igual, con vínculo a la fuente |
| Cambiar un producto que ya existe desde una fuente | ❌ | mismo archivo | Precio solo; lo demás como sugerencia |
| Saber si la lectura fue completa | ❌ Solo hay un aviso de texto cortado y otro de 50 productos | `import_ai.py:220`, `:225` | Señal obligatoria de «lectura completa» |
| Revisión periódica y elegir la frecuencia | ❌ | — | SUG-06 y SUG-10 |
| Lista de sugerencias guardada, con estado | ❌ «Qualify te sugiere», en Galería, muestra datos al vuelo y no guarda nada | `Qualify/catalog_page.py:1710-1722` | SUG-03 y SUG-05 |
| Fuente o código externo del producto | ❌ | `A/catalog/models.py:60-87` | Se guarda en la fila leída, no en `brand_products` |
| Historial de precios y deshacer | ❌ Solo la fecha del último cambio | `A/catalog/models.py:78-86` | SUG-02 |
| Protección contra pisar un cambio ajeno | ✅ para existencias · ❌ para el precio | `A/catalog/service.py:451` | SUG-01 |
| Leer Excel, CSV o una hoja de Google | ❌ Solo redactado en papel (CAT-03) | `docs/opciones-catalogo-whatsapp.md:30` | SUG-04, SUG-06 y SUG-07 |
| Retirar un producto sin borrarlo | ✅ «Dejar de ofrecer» lo archiva y «Volver a ofrecer» lo trae de vuelta | `Qualify/catalog_provider.py` (`deactivate_product`) | Igual, con aprobación |
| Aviso de piezas con el precio viejo | ✅ No mira productos archivados | `A/business_info/stale.py:208`, `:251` | Ampliar (SUG-08) |
| Ficha de inmueble con estado | ❌ | — | SUG-12 a SUG-14 |
| Conectores a cuentas de clientes para traer productos | ❌ | — | Fase 2, según la prueba |

### 1.1 Hallazgo: los datos del negocio están duplicados

| Dato | Lugar 1: datos del negocio | Lugar 2: menú de WhatsApp |
|---|---|---|
| Dirección, referencia, página web | `A/business_info/models.py:15-29` | Dirección como texto libre |
| Horario | `A/business_info/models.py:32-46` | Texto libre |
| Formas de pago | `A/whatsapp/models.py:795-801` | Texto libre |
| Domicilio (zona, costo, tiempo) y reservas | ❌ Sin columnas propias | Solo texto libre: `A/whatsapp/menus/starter.py:394-398` |

- El menú **no lee** los datos del negocio, y nada avisa si se contradicen. Un dueño que corrige su horario en un lugar sigue contestando con el viejo en el otro.
- El lector ya encuentra horario, dirección, domicilio, pagos y reservas, pero «Usar» solo llena el formulario del menú (`Qualify/whatsapp_menu_state.py:2521-2540`). Nunca toca los datos del negocio, que se editan en `/brand/negocio` (`Qualify/business_info_page.py:1`).
- **Consecuencia:** una sugerencia de horario aprobada debe decir dónde quedó y qué falta. SUG-16 lo hace; unificar los dos lugares es la decisión D5 (§15.4).

### 1.2 Hallazgo: el formulario del producto puede devolver un precio viejo

El formulario reenvía siempre el precio que cargó, aunque el dueño solo corrija la descripción (`Qualify/catalog_state.py:1319`, `Qualify/catalog_provider.py:124`). Hoy molesta poco. Con precios automáticos, un guardado cualquiera desharía la actualización sin aviso. Además hay **otra entrada** que escribe el precio, la de «Datos clave» de una pieza (`Qualify/catalog_provider.py:151`): compara justo antes de guardar, pero no en la misma operación. SUG-01 corrige ambas y es requisito de todo lo demás.

---

## 2. Problema, usuarios, objetivo y métricas

### 2.1 Problema y evidencia

El dueño cambia un precio, deja de vender algo o vende un inmueble, y Qualify no se entera. El dato viejo sigue en el menú de WhatsApp, en las respuestas y en las publicaciones por salir.

| Evidencia | Nivel | Dónde |
|---|---|---|
| En la puesta al día del negocio piloto salieron correcciones de precio, productos que ya no se vendían, productos nuevos y datos del negocio desactualizados. Todo se corrigió a mano | Un caso real, visto por el equipo | Sesión de trabajo con el negocio piloto (§5.7) |
| El catálogo de WhatsApp se pidió pensando en negocios con «muchas referencias», como ferreterías | Pedido del fundador, 2026-11-03. Que una ferretería lo quiera es **hipótesis**: no hay ninguna entre los clientes | `docs/opciones-catalogo-whatsapp.md:386`, `:389` |
| Un inmueble vendido que se sigue ofreciendo | **Hipótesis**, con un error corregido por un competidor de otro país como ancla | `docs/demanda-ventas-inmobiliario.md:580-591` |
| Un cliente que haya **pedido** sincronizar | **No hay ninguno** | — |
| Un cliente que lleve su lista en Excel, en hojas de Google o en un punto de venta comercial | **No se sabe.** El perfil del cliente no lo dice | `docs/perfil-cliente-pyme.md` |

### 2.2 Usuarios

| Usuario | Qué necesita |
|---|---|
| Dueño de tienda de comida o comercio pequeño, en el celular, entre clientes | Que sus precios estén al día sin revisar producto por producto |
| Asesor de una inmobiliaria pequeña | Que lo vendido deje de ofrecerse el mismo día |
| Operador que maneja varios negocios | Ver qué negocio tiene cambios por revisar o una fuente caída |

### 2.3 Objetivo

> Lo que Qualify publica y responde coincide con lo que el negocio vende hoy, con menos de cinco minutos de trabajo del dueño por semana `[SUPUESTO]` y sin que se retire nada sin su aprobación.

### 2.4 Métricas de éxito

Hoy no hay línea base: nada de esto se registra. Se miden con consultas a las tablas nuevas.

| Métrica | Cómo se mide | Meta |
|---|---|---|
| Negocios que lo usan | Negocios con una fuente y al menos dos lecturas completas en 30 días | 3 a los 60 días de la entrega 2 `[SUPUESTO]` |
| Sugerencias atendidas | Aprobadas o descartadas en 7 días ÷ creadas | ≥ 60 % `[SUPUESTO]` |
| Precios automáticos equivocados | Precios automáticos deshechos ÷ aplicados, por mes | ≤ 1 % `[SUPUESTO]` |
| Retiros propuestos por una lectura fallida o incompleta | Sugerencias de retiro cuya corrida no fue completa. Una «sin cambios» hereda el resultado de la última con ese contenido | **0**, es una regla, no una aspiración |
| Lecturas que terminan bien | Corridas completas o sin cambios ÷ corridas, por tipo de fuente | ≥ 90 % `[SUPUESTO]` |
| Tiempo para dejar el catálogo al día | De subir el archivo a la última decisión, mediana | ≤ 5 min `[SUPUESTO]` |
| Gasto en IA | Costo registrado por corrida, por negocio y mes | ≤ US$ 1 `[SUPUESTO]` |

---

## 3. Las cinco decisiones del fundador (2026-12-25)

| # | Pregunta | Respuesta | Qué obliga |
|---|---|---|---|
| 1 | ¿De dónde partimos? | «De ese lector» | Se reutiliza el lector del menú de WhatsApp; no se compra ni se escribe otro |
| 2 | ¿Qué fuentes entran en la primera versión? | «web y excel file, y excel link que es actualizada cada x periodo de tiempo» | Página web, archivo subido y enlace con frecuencia |
| 3 | ¿Qué se aplica sin aprobación? | «Solo los precios» | Con aviso y deshacer. Todo lo demás lo aprueba el dueño |
| 4 | ¿Cuándo entra la inmobiliaria? | «Primera version» | Ficha de inmueble con estado desde el inicio |
| 5 | ¿Qué enlaces? | «Google y directo» | Hoja de Google compartida por enlace y archivo `.xlsx` o `.csv` en una dirección web. Con OneDrive o SharePoint se avisa y se ofrece subir el archivo; conectar la cuenta de Microsoft queda para la fase 2 |

La prueba de conectores es la historia SUG-00. Ese mismo día el fundador pidió empezarla con Corsair, y se hizo con servicios simulados (§12.6). Faltan un proyecto de Google y dos cuentas de prueba para la parte real.

---

## 4. Ciclo de vida de una sugerencia (propuesto)

El fundador las ve como tareas que pueden **vencer en la siguiente sincronización**. Así funciona: ninguna vence por tiempo; la siguiente lectura la confirma, la reemplaza o la cierra.

```mermaid
stateDiagram-v2
    [*] --> Abierta: una lectura encuentra una diferencia o suma la última ausencia
    Abierta --> Aplicada: el dueño aprueba
    Abierta --> Descartada: «Dejar como está»
    Abierta --> Reemplazada: la fuente trae otro valor
    Abierta --> Cerrada_sola: ya no aplica
    Abierta --> Fuente_desconectada: el dueño quita la fuente
```

| Estado (código) | Quién lo dispara | Motivo que ve el dueño en el historial | Qué sigue |
|---|---|---|---|
| Abierta (`open`) | Una lectura | «Por revisar» | Cualquiera de los siguientes |
| Aplicada (`applied`) | El dueño, una por una o en grupo | «La aprobaste» | Final. Se puede deshacer |
| Descartada (`rejected`) | El dueño | «La dejaste como estaba» | Final. No vuelve con el mismo valor |
| Reemplazada (`superseded`) | Una lectura posterior | «Tu lista cambió otra vez» | Final. Nace otra con el valor nuevo |
| Cerrada sola (`obsolete`) | Una lectura, o un cambio hecho a mano | «Ya no hacía falta»: la fuente volvió al valor anterior, el dueño ya hizo el cambio, el producto reapareció o se archivó | Final |
| Fuente desconectada (`source_removed`) | El dueño | «Desconectaste esa lista» | Final |

- **Un precio automático no pasa por aquí.** Se aplica, queda en el historial y se puede deshacer.
- **Una sola abierta por producto y dato.** Lo garantiza la base de datos, no el código.
- **Si al aprobar el valor ya cambió**, no se escribe nada: la sugerencia sigue abierta y muestra el valor actual.
- **Una lectura incompleta** solo mueve sugerencias de los productos que sí leyó. Las de retiro esperan una completa.
- **Una lectura sin cambios** puede abrir un retiro, porque suma la ausencia que faltaba (§5.5), y revisa las abiertas contra lo que hoy tiene Qualify.
- Los dos ejemplos del pedido: si el dueño ya archivó el producto o marcó el inmueble como vendido, la sugerencia se cierra como `obsolete` al abrir la pantalla o en la siguiente lectura, lo que pase primero.

---

## 5. Reglas de sincronización (propuestas)

### 5.1 Cómo se reconoce un producto entre lecturas

`brand_products` no guarda fuente ni código. **No se le agrega**: un producto puede venir de dos fuentes. El vínculo vive en cada fila leída.

| Fuente | Con qué se reconoce, en orden |
|---|---|
| Excel, CSV u hoja con código | La columna que el dueño marcó como código. Se conservan los ceros a la izquierda |
| Página con datos estructurados (la ficha que muchas tiendas publican para los buscadores) | El código del producto; si no hay, su dirección web |
| Lista sin código, o página leída por IA | El nombre sin mayúsculas ni tildes, más la presentación si se pudo leer |

La primera vez se propone el vínculo cuando el nombre coincide exacto, también con archivados, y el dueño los confirma juntos. **Un parecido que no es exacto nunca se vincula solo.**

### 5.2 Altas, cambios, retiros y casos raros

| Caso | Regla |
|---|---|
| Producto nuevo | Sugerencia de alta. Puede traer descripción y categoría |
| Ya existe en el catálogo | Se vincula; no se crea otro |
| Existe archivado y reaparece | Sugerencia «Volver a mostrarlo». Nunca se activa solo |
| Cambio de precio | Automático si pasa los frenos de §5.4; si no, sugerencia |
| Cambio de nombre, con código | Sugerencia con el nombre nuevo; el vínculo no se pierde |
| Cambio de nombre, sin código | Una sola pregunta: «¿Es el mismo producto con otro nombre?» |
| Cambio de descripción, categoría o foto | **Fuera de la primera versión.** La IA redacta distinto cada vez y daría cambios falsos |
| Falta en la fuente | Sugerencia de retiro, solo con la regla de §5.3 |
| Código repetido en la lista | Esas filas no aplican precios ni retiros; se avisa con su número de fila |
| Mismo nombre, distinto precio (tallas) | Se marca como dudoso. **Hoy el lector descarta el segundo sin avisar** (`import_ai.py:1157`) |
| Fila con solo el nombre | Puede ser un título de sección: no se propone |
| Sugerencia descartada que reaparece | No reaparece con el mismo valor. Sí cuando la fuente trae otro. Un retiro descartado solo vuelve si el producto reaparece y falta de nuevo |

### 5.3 Cuándo una ausencia se vuelve un retiro

Se propone retirar un producto **solo si se cumple todo**:

1. Estaba vinculado a esa fuente.
2. La lectura fue **completa** (§5.5) y el dueño declaró que ahí están todos sus productos.
3. Falta en varias lecturas completas seguidas, con 20 horas o más entre ellas: archivo subido 1, enlace 2, página web 3 `[SUPUESTO]`. Una lectura «sin cambios» también cuenta si la última con ese contenido fue completa (§5.5).
4. En la página web, además, su nombre no aparece en ningún lugar del texto. Es una búsqueda literal, sin IA.
5. Ninguna otra fuente activa lo sigue trayendo.

Un retiro **nunca es automático** y siempre es archivar, no borrar.

**Límites que hay que saber:** con revisión semanal, un retiro desde la web tarda unas tres semanas en proponerse. Y el lector abre una sola dirección, hasta 12.000 caracteres y 50 productos (`import_ai.py:159`, `:190`): una tienda con varias páginas sirve para altas y precios, **nunca para retiros**.

### 5.4 Qué se aplica solo y qué necesita aprobación

| Cambio | Lista (subida o por enlace) | Datos estructurados de la web | Texto de la web leído por IA |
|---|---|---|---|
| Precio | Solo, con frenos | Solo, con frenos | **Sugerencia de un toque hasta medir el lector** (decisión D1, §15.4) |
| Alta, retiro, nombre, estado de un inmueble | Aprobación | Aprobación | Aprobación |
| Horario, dirección, formas de pago | — | — | Aprobación |
| Enviar a Meta el catálogo de WhatsApp | Una persona (ADR 48) | Una persona | Una persona |

**La regla del precio compara tres valores:** el último que trajo la fuente (la base), el que trae hoy y el que tiene Qualify.

| Situación | Resultado |
|---|---|
| Primera lectura: todavía no hay base | Si el precio es distinto, sugerencia. El automático empieza en la siguiente |
| La fuente no cambió | Nada, aunque Qualify tenga otro precio: el dueño lo editó y se respeta |
| La fuente cambió y Qualify sigue en la base | Se aplica solo, si pasa los frenos |
| La fuente cambió y Qualify ya tiene ese valor | Se anota, sin aviso |
| La fuente cambió y Qualify tiene un tercer valor | Sugerencia: hubo una edición a mano |

Descartar o deshacer deja la base en el valor nuevo. Por eso **la siguiente lectura no repite lo que el dueño deshizo**.

**Frenos: cualquiera convierte el precio en sugerencia.**

| Freno | Valor inicial |
|---|---|
| Salto grande | Más de 30 % arriba o abajo `[SUPUESTO]` |
| Número muy fuera del resto de la columna | 12 entre miles: la hoja pudo convertir «12.000» en 12 |
| Número escrito en texto ambiguo | «12,000»: se pregunta. Hoy el lector lo toma como 12.000 (`import_ai.py:848`) |
| Moneda distinta o ausente | En listas, el dueño la fija al conectar |
| Vacío, cero, rango o «consultar» | Lo automático nunca borra un precio |
| El producto no tenía precio | Publicarlo por primera vez lo decide el dueño |
| Editado a mano desde la última lectura | Gana el dueño |
| Dos fuentes con valores distintos | Solo aplica la que el dueño marcó para el precio |
| Promoción | Dos precios juntos, «antes», «oferta», «2x1» |
| Vínculo sin confirmar o fila dudosa | Siempre |
| Cambian más del 50 % de los precios, con un mínimo de 10 `[SUPUESTO]` | Una sola pregunta para todo el grupo |

El último freno puede molestar donde todos los precios se mueven con la tasa de cambio. Se revisa con los datos del primer mes. Al conectar una lista, el dueño confirma de 3 a 5 productos tal como se guardarían; sin eso no hay precios automáticos.

### 5.5 Si la lectura falla o llega incompleta

**Una lectura fallida o incompleta nunca significa «quitaron todo».**

| Resultado de la lectura | Qué hace Qualify |
|---|---|
| Completa | Altas, cambios y cuenta de ausencias |
| Parcial (texto cortado, 50 productos, filas ilegibles) | Altas y cambios de lo leído. **Ninguna ausencia** |
| Sin cambios | No vuelve a comparar ni llama a la IA: cuesta cero. **Cuenta como completa si la última lectura con ese mismo contenido lo fue**, y entonces suma una ausencia a lo que ya faltaba |
| Falla temporal | Reintenta a 1, 5, 15 y 60 minutos. Avisa a la quinta |
| Sin permiso o no existe | Avisa tras dos lecturas seguidas. El catálogo queda igual, con la fecha de la última buena |
| Formato inesperado (falta la pestaña o una columna, llegó una página en vez de un archivo) | Avisa de inmediato y no compara nada |

- **Completa** exige llegar al final sin tocar ningún tope. En la web, además, que no se haya descartado ningún producto. En listas, 5 % de filas ilegibles o menos `[SUPUESTO]`.
- **Freno general:** si llegan cero filas, o faltan más del 30 % de los productos vinculados con un mínimo de 5 `[SUPUESTO]`, no se aplica nada de esa lectura, **tampoco los precios**, y se hace una sola pregunta.
- Una lectura fallida no suma ni reinicia la cuenta de ausencias, y deja las sugerencias abiertas como estaban.
- **Por qué cuentan las lecturas sin cambios:** una lista suele cambiar una vez y quedarse igual. Si no contaran, un producto que se quitó nunca llegaría a 2 o 3 ausencias y su retiro no se propondría jamás.
- Una lectura retenida por el freno general no suma ausencias, tampoco si se repite sin cambios, hasta que el dueño responda.

### 5.6 Conflictos

| Conflicto | Gana |
|---|---|
| El dueño editó a mano | El dueño |
| Dos fuentes distintas | La marcada para el precio. Sin marca, ninguna aplica sola |
| Dos personas aprueban a la vez | La primera; la otra ve «Ya estaba aplicado» |
| Dos lecturas de la misma fuente a la vez | Solo una escribe |

### 5.7 Caso de prueba: las sugerencias de la sesión de trabajo

El pedido dice que **todas** las sugerencias de esa sesión deberían aparecer en el módulo. Esta tabla dice dónde queda cada una; sirve de prueba de aceptación con datos inventados del mismo tipo.

| Qué salió con el negocio piloto | Dónde queda | Historia |
|---|---|---|
| Correcciones de precio, también de bebidas | Precio automático o sugerencia, según los frenos | SUG-03 |
| Productos que ya no se vendían | Sugerencia de retiro | SUG-03 |
| Un producto que parecía sobrar y **sí** se vende | «Dejar como está», y no vuelve | SUG-03 |
| Platos y bebidas nuevas | Sugerencia de alta | SUG-03 |
| Descripciones | Solo al crear el producto. Cambiar una existente queda **fuera** | — |
| Fotos de productos | **Fuera** de la primera versión: se agregan en Galería | — |
| Horario y dirección del negocio | Sugerencia de datos del negocio, siempre con aprobación | SUG-16 |
| Página web del negocio | **Fuera**: el lector no la propone; se escribe a mano | — |
| Horario del menú de WhatsApp, domicilio y ubicación | **Fuera**: hoy son texto libre del menú. SUG-16 avisa que hay que revisarlo | D5 |

---

## 6. Flujos del dueño y textos exactos (propuestos)

Primero celular: 360 px, una columna, una decisión por paso, botones de 44 px o más, y ningún estado señalado solo con color. Reglas en `docs/ux-guia-navegacion.md`.

**Nombre de la pantalla.** En la app, «Sugerencias» ya es el botón que abre el panel del asistente (`Qualify/ui/primitives.py:1722`). Usar el mismo nombre para otro lugar rompe la regla N1. Se propone **«Tus datos al día»**, dentro de Galería, con tres pestañas: **Por revisar** (con contador), **De dónde vienen** e **Historial**. El nombre final lo valida `ux-designer`.

**Pantalla vacía**

> **Tus datos al día**
> Cambia tus precios en tu lista y Qualify los trae solo. Lo demás te lo mostramos para que decidas.
> **[ Agregar mi lista ]**

### 6.1 Conectar una fuente

**Paso 1 de 5 · ¿Dónde tienes tu lista?**

| Opción | Texto de ayuda |
|---|---|
| Un archivo de Excel | «Súbelo desde tu teléfono o computador» |
| Una hoja de Google | «Pega el enlace y la revisamos por ti» |
| Un archivo en tu página | «Pega la dirección del archivo de Excel» |
| Mi página web | «Leemos los productos que muestras ahí» |

En la entrega 1 solo se ve la primera; las demás aparecen cuando funcionan (regla N10).

**Paso 2 de 5 · Trae tu lista**

- Archivo: **[ Elegir archivo ]** · «Excel (.xlsx) o CSV, de hasta 5 MB».
- Hoja de Google, antes de pegar:

> **Antes de pegar el enlace**
> Tu lista debe estar compartida con «Cualquier persona con el enlace», solo para ver. Quien tenga ese enlace podrá abrir todo el archivo, incluidas las pestañas y columnas que ocultaste.
> No dejes ahí costos, proveedores, ganancias ni datos de tus clientes. Lo más seguro es tener un archivo aparte, solo con lo que vendes.
> Cuando quieras, puedes dejar de compartirlo desde Google.

**Paso 3 de 5 · ¿Qué es cada columna?** Llega prellenado: Nombre, Precio, Código (si tienes), Moneda. Si hay varias pestañas: «¿En cuál pestaña están tus productos?».

**Paso 4 de 5 · ¿Están bien estos precios?** Tres a cinco productos como quedarían: «Camiseta: $ 12.000». **[ Sí, están bien ]** · **[ No, corregir ]**. Y una pregunta más:

> **¿En esta lista está todo lo que vendes?**
> ( ) Sí, es mi lista completa. *Si quitas un producto, te preguntaremos si también lo quitas de aquí.*
> ( ) No, solo una parte. *Nunca te propondremos quitar productos.*

**Paso 5 de 5 · Revisa y confirma** «Revisaremos tu hoja de Google una vez al día. Los precios se actualizan solos y te avisamos. Todo lo demás te lo preguntamos.» **[ Empezar ]**

**Mensajes cuando no se puede leer**

| Caso | Texto |
|---|---|
| OneDrive o SharePoint | «Todavía no podemos leer enlaces de OneDrive o SharePoint. Descarga el archivo y súbelo aquí, o pásalo a Hojas de cálculo de Google y pega ese enlace.» **[ Subir el archivo ]** |
| Hoja privada | «No pudimos abrir tu lista. En Google toca Compartir, elige “Cualquier persona con el enlace” como Lector y pega el enlace de nuevo.» |
| Enlace de una carpeta | «Ese enlace es de una carpeta. Pega el enlace del archivo de tu lista.» |
| `.xls`, `.ods` o con contraseña | «Guarda el archivo como .xlsx, sin contraseña, y súbelo de nuevo.» |
| Llegó una página, no un archivo | «Ese enlace abre una página, no un archivo de Excel.» |
| Muy grande | «Tu archivo es muy grande. Deja solo la lista de lo que vendes y súbelo de nuevo.» |
| Página sin texto que se pueda leer | «No pudimos leer los productos de tu página. Sube tu lista en Excel y seguimos con ella.» |

### 6.2 Elegir cada cuánto

> **¿Cada cuánto revisamos tu lista?**
> Cada hora · Una vez al día · Una vez a la semana · Solo cuando yo lo pida

- Enlaces: las cuatro opciones, «Una vez al día» marcada. Página web: sin «Cada hora», «Una vez a la semana» marcada `[SUPUESTO]`. Un archivo subido no tiene frecuencia: se sube otro.
- Las revisiones diarias y semanales salen de madrugada, en la hora del negocio. Con «Cada hora» se avisa: «Si un precio cambia mientras un cliente está pidiendo, tendrá que volver a elegir ese producto».
- En la ficha de la fuente: «Última revisión: hoy, 3:10 a. m. · Todo bien», **[ Revisar ahora ]**, **[ Pausar ]**, **[ Quitar esta lista ]**.
- Al quitarla: «Dejaremos de revisar tu lista. Tus productos se quedan como están. Si ya no la usas, recuerda dejar de compartirla en Google.»

### 6.3 Revisar, uno por uno o en grupo

| Tipo | Tarjeta | Botones |
|---|---|---|
| Precio por revisar | «**Jugo de mango** · En Qualify: $ 6.000 · En tu lista: $ 9.000. Subió más de lo normal; ¿está bien?» | **Cambiar precio** · Dejar como está |
| Alta | «**Limonada de coco** está en tu lista y no en Qualify. $ 8.000» | **Agregar** · No agregar |
| Retiro | «**Sopa del día** ya no está en tu lista. Está en 2 publicaciones programadas y 1 anuncio activo.» | **Quitar de mis productos** · Dejar como está |
| Vuelve | «**Torta de queso** volvió a tu lista. La habías quitado.» | **Volver a mostrarla** · Dejar como está |
| Otro nombre | «¿**Arepa mixta** es la misma **Arepa combinada** con otro nombre?» | **Sí, es la misma** · No, son distintas |
| Inmueble | «En tu lista, **Apartamento 302** aparece como vendido.» | **Marcar como vendido** · Dejar como está |
| Horario | «Tu página dice que los domingos abres de 9 a. m. a 2 p. m. En Qualify dice cerrado.» | **Usar este horario** · Dejar como está |

- Cada tarjeta dice de dónde salió: «Fila 14 de tu lista» o «Tu página dice: “Jugo de mango 9.000”».
- **En grupo:** filtro por tipo y **[ Seleccionar todos ]**. Un retiro nunca entra en un grupo con otros tipos. Antes de aplicar: «Vas a agregar 6 productos.» **[ Agregar 6 ]** · «Seguir revisando».
- **Resultado completo, nunca a medias:** «Agregamos 5. Uno cambió mientras lo revisabas y sigue aquí.»
- **Freno general:** «En tu lista faltan 18 de 40 productos. ¿Los quitaste o hubo un problema con el archivo?» **[ Los quité, muéstrame cuáles ]** · **[ Fue un error, no cambies nada ]**
- **Sin pendientes:** «¡Al día! Tu próxima revisión es mañana.» **[ Ver historial ]**

### 6.4 Aviso de precios, historial y deshacer

Un aviso por revisión, no por producto. La primera línea sale desde la entrega 1 (SUG-05), porque volver a subir un archivo ya aplica precios; las otras dos, desde la entrega 2 (SUG-08):

> Actualizamos 6 precios desde tu lista. **Ver cambios** · **Deshacer**
> 2 publicaciones programadas todavía muestran el precio anterior. **Revisarlas**
> Tu catálogo de WhatsApp quedó desactualizado. **Actualizar también en WhatsApp**

- **Historial**, por fecha: «Jugo de mango · $ 6.000 → $ 6.500 · desde tu lista · hoy, 3:10 a. m.» **[ Deshacer ]**. Los cambios a mano dicen quién los hizo.
- **Al deshacer uno:** «Listo. Jugo de mango volvió a $ 6.000.»
- **Deshacer todo:** «Vas a devolver 6 precios a como estaban antes de hoy.» **[ Devolver 6 precios ]** y, al terminar, «Listo. Devolvimos 6 precios.»
- Si el dueño ya había editado uno: «Devolvimos 5 precios. El de Jugo de mango lo cambiaste tú después; lo dejamos como está.»
- Deshacer no vence. No recupera un pedido ni un mensaje ya enviado, y la pantalla no lo promete.

### 6.5 Fuente con problemas

> **No pudimos abrir tu lista**
> Tus productos siguen igual que en la última revisión, el lunes 14. En Google, comparte la hoja con «Cualquier persona con el enlace».
> **[ Ya la compartí, probar de nuevo ]** · **[ Subir un archivo ]**

Se ve en la app. Un correo solo tras dos fallas seguidas, no por cada una (SUG-08). Los textos de tope mensual y de pausa por inactividad de la página web están en SUG-10.

---

## 7. Qué toca una baja o un cambio de precio

**Lo que pasa hoy** cuando el dueño cambia un precio o archiva un producto, y lo que agrega la épica.

| Dónde | Cambio de precio (hoy) | Baja (hoy) | Qué se propone |
|---|---|---|---|
| Piezas programadas | Aviso de precio viejo (`A/business_info/stale.py:208`) | Avisa **solo si la pieza tiene el precio impreso** (`A/business_info/stale.py:208-283`). En los dos casos la pieza se publica: quien publica no revisa el catálogo (`A/planner/publishable.py`) | Cambio de precio: avisar y publicar. Baja: **detenerla y preguntar** (fundador, 2026-12-25) |
| Plan mensual | Usa el precio nuevo | Salta ese mes (`A/planner/monthly_post.py:118-130`) | Igual |
| Anuncio carrusel activo | El título quedó con el precio viejo en Meta (`A/ads/carousel.py:31`) | Sigue corriendo | Avisar con el nombre del anuncio. Pausarlo lo decide el dueño |
| Otros anuncios activos | No guardan qué producto muestran (`A/ads/promotions.py:36-55`) | Igual | Aviso general: «Revisa si alguno de tus anuncios muestra este producto» |
| Menú de WhatsApp | Inmediato: lee el catálogo en vivo (`A/whatsapp/catalog.py:120-140`) | Deja de ofrecerse | Igual |
| Pedido en curso | **No se puede pagar** si el precio ya no es el que vio el cliente (`A/whatsapp/catalog.py:163`) | Igual | Revisar de madrugada por defecto |
| Respuestas nuevas del asistente | Usan el precio nuevo (`A/assisted/grounding.py:215`) | No lo mencionan | Igual |
| Respuesta redactada y sin aprobar | Conserva el precio viejo; no encontramos nada que lo avise | Igual | Queda como riesgo R7; fuera de la primera versión |
| Catálogo de WhatsApp en Meta | Queda desactualizado hasta que una persona lo actualice (`A/whatsapp/catalog_sync/service.py:1-4`) | Igual | Botón en el mismo aviso. **Lo toca una persona** (ADR 48) |

Archivar conserva el producto, sus fotos y las piezas hechas. Borrar no es una opción: rompería o perdería datos ligados (`A/creative/models.py:1297`, `A/catalog/models.py:147`).

---

## 8. Dos recorridos completos

Negocios, productos y precios **inventados**.

### 8.1 Tienda de comida: «Arepas La Esquina Inventada»

| Momento | Qué pasa | Qué ve el dueño |
|---|---|---|
| Lunes | Sube `lista.xlsx` con 40 productos. 34 coinciden por nombre con su Galería y 6 no | Confirma los 34 juntos y 4 precios de muestra. Marca «es mi lista completa» |
| Lunes | Hay 5 precios distintos y 6 altas. Como es la primera vez y no hay base, los 5 se muestran como sugerencia | «11 cambios por revisar». Cambia los 5 precios y agrega los 6 |
| Martes | Pasa la lista a una hoja de Google, pega el enlace y elige «Una vez al día». Dice que reemplaza el archivo del lunes | «¡Al día! Tu próxima revisión es mañana.» |
| Jueves | Sube 3 precios un 10 % y escribe mal otro: 60.000 en vez de 6.000 | «Actualizamos 3 precios desde tu lista» y una sugerencia: «Subió más de lo normal». La deja como está |
| Jueves | Una pieza del sábado lleva un precio viejo impreso | «1 publicación programada todavía muestra el precio anterior. Revisarla» |
| Viernes | Deja de compartir la hoja por error | El domingo, tras la segunda falla: «No pudimos abrir tu lista». Ningún producto cambia |
| Domingo | La comparte otra vez, ya sin la «Sopa del día», y toca «Ya la compartí, probar de nuevo» | Nada todavía: es la primera ausencia |
| Martes | Segunda ausencia, con más de 20 horas entre las dos. La hoja no cambió desde el domingo: esa lectura «sin cambios» también cuenta | «Sopa del día ya no está en tu lista. Está en 1 publicación programada.» La quita, y sale del menú de WhatsApp |
| Miércoles | Se arrepiente de un precio | Historial → **Deshacer**. La revisión siguiente no lo vuelve a cambiar |

### 8.2 Inmobiliaria: «Hogares de Ejemplo»

| Momento | Qué pasa | Qué ve el asesor |
|---|---|---|
| Día 1 | Sube un Excel con 25 inmuebles: código, operación, zona, área, precio, estado | Paso 3: elige «Estado» y «Código». Después ve «25 cambios por revisar»: son 25 altas, y ninguna ficha se crea todavía |
| Día 1 | Selecciona todas las altas y las aprueba en grupo | «Vas a agregar 25 inmuebles.» **[ Agregar 25 ]**. Ahora sí, cada inmueble queda con su ficha y su estado |
| Día 1 | Un precio es de $ 1.250.000.000 | Se lee bien (hoy el lector lo descartaría, `import_ai.py:888`) |
| Día 8 | Vuelve a subir la lista: el `A-302` dice «vendido» y el `C-10` bajó de precio | El precio del `C-10` se actualiza con aviso. «En tu lista, Apartamento 302 aparece como vendido» espera su toque |
| Día 8 | Toca **Marcar como vendido** | El 302 deja de ofrecerse en Crear y en las respuestas. «Está en 1 anuncio de carrusel activo. Revísalo» |
| Día 9 | Otro asesor marcó el `B-14` como arrendado a mano; la lista lo confirma después | No se crea ninguna sugerencia. Si había una abierta, se cierra sola: «Ya no hacía falta» |
| Día 15 | Sube por error un archivo con 3 filas | «En tu lista faltan 22 de 25 inmuebles. ¿Los quitaste o hubo un problema con el archivo?». No cambia nada |
| Siempre | Los inmuebles no aparecen en el carrito, el pago ni el catálogo de WhatsApp | — |

**Límite honesto:** la página web solo aporta altas y precios. El lector no reconoce «vendido», así que **el estado de un inmueble solo puede venir de una lista o de la mano del asesor**.

---

## 9. Alcance

> Reemplazado el 2026-12-25: los enlaces pasan a después de la primera versión, y la página web entra con revisión periódica. Corregido el 2026-12-26: las inmobiliarias sí entran en la primera versión, con la misma ficha que cualquier negocio. Orden vigente: [la épica única, de Conectores a Contenido](epicas-conectores-a-contenido.md). Lo que sigue se conserva como historia.

### 9.1 Primera versión, en cuatro entregas

| Entrega | Qué puede hacer el dueño | Historias |
|---|---|---|
| **E1 · Subo mi Excel y reviso los cambios** | Subir su lista, recibir un aviso de los precios que se actualizaron solos, revisar lo demás en grupo, ver el historial y deshacer | SUG-00 a SUG-05 |
| **E2 · Mi enlace se actualiza solo** | Pegar una hoja de Google o la dirección de un archivo, elegir cada cuánto y saber qué quedó con el dato anterior | SUG-06 a SUG-08 |
| **E3 · Mi página web** | Lo mismo con su página, y sugerencias de horario, dirección y pagos | SUG-09 a SUG-11, SUG-16 |
| **E4 · Inmuebles** | Ficha con estado, y estado desde el Excel | SUG-12 a SUG-14 |

**La E4 puede ir en paralelo, pero no desde el inicio.** SUG-12 y SUG-13 no usan el motor de comparación; sí necesitan el historial, así que empiezan cuando SUG-02 esté en `main`. SUG-14 espera además el lector de Excel y la pantalla (SUG-04 y SUG-05).

**Fase 2:** hoja privada de Google y cuenta de Microsoft (SUG-15); conectores nuevos cuando un cliente los pida (§10.4); catálogos largos o páginas de varias secciones.

**Fuera de alcance:** cambiar descripciones, categorías y fotos; existencias; tallas y variantes como un solo producto; portales inmobiliarios; escribir en la lista del cliente; retirar, pausar o publicar sin aprobación; enviar solo el catálogo a Meta; domicilio, reservas y textos del menú de WhatsApp; archivos `.xls` y `.ods`.

### 9.2 ¿Se sostiene la hipótesis del pedido?

*«MVP con web y Excel/CSV subido a mano; conectores en fase 2».* **Se sostiene en lo central y cambia en cuatro puntos:**

| Punto | Qué cambia | Por qué |
|---|---|---|
| Conectores en fase 2 | Se mantiene | Corsair y Activepieces no detectan filas borradas de una hoja; en Windmill no lo verificamos `[NV]`. Contamos con hacer esa comparación nosotros (§12) |
| Excel solo a mano | Se suma el **enlace que se actualiza** | Decisión 2 y 5. Sin conectar cuentas: usa enlaces compartidos |
| La web primero | Va **tercera**; primero el archivo | Un archivo trae números exactos y permite probar comparación y deshacer sin errores de la IA. El lector actual no dice si leyó todo, corta a 12.000 caracteres y para en 50 productos |
| Inmuebles | Entran en la primera versión | Decisión 4 |

**Una diferencia que conviene ver:** el estudio de demanda puso primero dos fuentes que ya existen, el sistema de pedidos propio de un negocio de comida y el sistema inmobiliario que administra el fundador, y dejó Excel para «cuando alguien traiga su hoja». La decisión 2 manda y este plan la sigue. Si el sistema de pedidos se quiere como piloto real, entra detrás del mismo contrato (§13.4) después de la E2. Contexto: `docs/opciones-conectar-sistema-de-pedidos.md`.

---

## 10. Integraciones de Qualify: ¿cuáles conviene pasar a conectores?

Un **conector** es una pieza ya hecha que se entiende con otro servicio (Google, Shopify) y se encarga del permiso del cliente. Solo tiene sentido donde se usa **la cuenta del cliente**: con una clave nuestra no hay nada que el cliente conecte.

**Conclusión: no se migra ninguna integración construida.** Los conectores solo aportarían en fuentes nuevas. Tres razones: los de mensajes y publicación pasarían datos de clientes por un tercero (el argumento del ADR 23); un conector con nuestra propia app no evita la revisión de la plataforma; y lo construido ya hace más que publicar y leer.

Tamaño en líneas de código / pruebas, aproximado. «90 d» = cambios registrados en 90 días, como medida del costo de mantenerla. «En producción» quiere decir que el código y su configuración existen; no se comprobó ningún servidor.

### 10.1 Con la cuenta del cliente: estado y tamaño

| Integración | Estado | Tamaño | 90 d y mantenimiento | Archivo |
|---|---|---|---|---|
| Instagram | ✅ En producción | ~24.000 / ~43.600 | 182 · versión v26.0 de Meta | `A/publishing/platforms.py:19`, `A/config.py:30` |
| Facebook (publicar) | ❌ La página solo se usa para avisos y anuncios | Incluido arriba | — | `A/publishing/platforms.py:19` |
| Meta Ads | ✅ Construido | ~29.900 / ~24.900 | 165 · v26.0 | `A/connections/ad_accounts.py:494` |
| WhatsApp | ✅ En producción. Mixta: cuenta del cliente con acceso nuestro | ~82.500 / ~59.900 | 633 | `A/whatsapp/connect.py:6-12` |
| Catálogo de WhatsApp | ✅ Construido; el ADR 48 sigue `PROPUESTO` | ~4.800 / ~2.100 | 13 | `A/whatsapp/catalog_sync/service.py` |
| TikTok | ✅ Construido; apagado mientras no tenga claves | ~3.900 / ~2.600 | 20 | `deploy/.env.prod.example:178` |
| Pinterest | ✅ Construido, no habilitado al 2026-11-09 | ~2.500 / ~2.300 | 9 | `A/pinterest/service.py:247` |
| Canva | ✅ Construido, por operador y no por negocio | ~1.750 / ~600 | 9 | `A/canva/service.py:199` |
| Microsoft Clarity | ✅ Construido; el cliente pega su clave | ~2.000 / ~900 | 11 | `A/clarity/service.py:63` |
| Google Ads | ❌ Solo propuesta | — | — | `docs/adr-46-google-ads-lectura-mcc.md` |
| Shopify | ❌ Solo diseño | — | — | `docs/arquitectura.md:154` |
| Google Business Profile | ❌ Sin código | — | — | — |
| Google Sheets y Excel | ❌ Sin código | — | — | — |

### 10.2 Con la cuenta del cliente: qué haría un conector

Las tres herramientas estudiadas a fondo se miraron por las fuentes de catálogo. **Las operaciones de Instagram, Facebook, Meta Ads, WhatsApp, TikTok, Pinterest, Canva y Google Ads no se compararon una por una** `[NV]`: Corsair declara tener esos plugins; en Activepieces y Windmill no se buscaron. La segunda columna dice qué hace hoy la nuestra: es lo mínimo que un conector tendría que igualar.

| Integración | Qué hace hoy la nuestra: lo que un conector tendría que cubrir | Aprobación que exige y qué hace un conector con ella | Qué cubre un conector y qué falta | Riesgo de datos si pasa por un tercero | Veredicto |
|---|---|---|---|---|---|
| Instagram | Publica, lee y responde comentarios y mensajes directos, lee menciones y recibe avisos | App Review de Meta. Con app propia: **igual**. Gestionado: **se traslada** a la app del proveedor | Corsair tiene plugin; no comparado `[NV]` | Mensajes y comentarios de clientes finales | **Mantener** (ADR 23, 29) |
| Facebook (publicar) | No publica. La página se usa para recibir avisos y para anuncios | Igual que Instagram | Corsair tiene plugin; no comparado `[NV]` | Permiso de la página | **Mantener** en la misma app si se construye |
| Meta Ads | Crea y edita anuncios, lee resultados, maneja formularios y públicos, recibe avisos | Acceso avanzado a anuncios: **igual** o **trasladado** | Corsair tiene plugin; no comparado `[NV]` | Cuenta publicitaria y clientes interesados | **Mantener** (ADR 38) |
| WhatsApp | Envía y recibe mensajes, plantillas, campañas y formularios (*Flows*), y lee estadísticas | Acceso avanzado para números de terceros: **igual** | El plugin de Corsair solo admite pegar una clave; operaciones no comparadas `[NV]` | Conversaciones y pedidos | **Mantener** |
| Catálogo de WhatsApp | Carga productos y los vuelve a sincronizar cuando una persona lo pide | Permiso `catalog_management`: **igual** | No comparado `[NV]` | Productos y precios | **Mantener** (ADR 48) |
| TikTok | Sube borradores. Sin publicación programada | Auditoría de TikTok: **igual** o **trasladada** `[NV]` | Corsair tiene plugin; no comparado `[NV]` | Permiso de la cuenta, videos | **Mantener**, sin publicación programada |
| Pinterest | Lee tableros y pines | Nivel de acceso con video del permiso ([Pinterest](https://developers.pinterest.com/docs/key-concepts/access-tiers/)): **igual** | Corsair tiene plugin; no comparado `[NV]` | Tableros y pines | **Mantener** |
| Canva | Envía una pieza y la trae editada | Revisión pública para llegar a clientes (`docs/canva-integracion.md:48`): **igual** | Corsair tiene plugin; no comparado `[NV]` | Diseños del operador | **Mantener** |
| Microsoft Clarity | Lee la analítica | Ninguna que hayamos visto | No se buscó `[NV]` | Analítica de la página | **Mantener** |
| Google Ads | Nada: sin código | Lectura con nuestra cuenta (ADR 46). Con conector: no comparado | Corsair tiene plugin; no comparado `[NV]` | Gasto y campañas | **Mantener** el ADR 46 |
| Shopify | Nada: sin código | App pública con revisión obligatoria ([Shopify](https://shopify.dev/docs/apps/launch/distribution)). Gestionado por Corsair: **se traslada** | Leer productos: Corsair, Activepieces y Windmill. Aviso de borrado: solo Corsair | Las llamadas pasarían por Corsair en la vía gestionada | **Solo para lo nuevo**, cuando un cliente lo pida |
| Google Business Profile | Nada: sin código | Ficha verificada con 60 días o más y aprobación de Google ([Google](https://developers.google.com/my-business/content/prereqs)): **igual** con app propia | Corsair **no lista reseñas** ([docs](https://docs.corsair.dev/plugins/googlebusinessprofile/api)); la API de Google sí permite leerlas y responderlas ([Google](https://developers.google.com/my-business/content/review-data)) | Reseñas y ficha | **Descartar el conector**. Si se quieren reseñas, directo con Google |
| Google Sheets | Nada: sin código | Por enlace: ninguna. Hoja privada: depende del permiso (§13.2) | Las tres leen filas. **Corsair y Activepieces no detectan filas borradas**; Windmill `[NV]` | Lista de precios | Por enlace, **nuestro**. Hoja privada, **solo para lo nuevo**, según SUG-00 |
| Excel en Microsoft | Nada: sin código | Verificación de editor ([Microsoft](https://learn.microsoft.com/en-us/entra/identity-platform/publisher-verification-overview)): **igual** con app propia | Las tres leen filas. Activepieces no detecta borradas; Corsair no trae avisos; Windmill `[NV]`. La API de libros no admite OneDrive personal ([Microsoft](https://learn.microsoft.com/en-us/graph/api/resources/excel)) | Lista de precios | Archivo subido, **nuestro**. Cuenta conectada, **solo para lo nuevo** |

### 10.3 Con una clave nuestra: no son candidatas

El cliente no conecta nada, así que un conector no elimina ninguna aprobación. **Veredicto común: mantener.** Las operaciones no se compararon con las de un conector porque no hay cuenta del cliente que conectar. La columna «Aprobación» dice si el proveedor nos exige alguna a nosotros.

| Integración | Estado | Tamaño | 90 d | Aprobación | Qué datos ve el proveedor | Archivo |
|---|---|---|---|---|---|---|
| BytePlus (imagen, video, voz) | ✅ En producción | ~2.600 / ~6.000 | 17 | No verificada | Fotos e instrucciones de las piezas | `A/creative/composition.py:121`, `:188` |
| Anthropic | ✅ En producción | ~1.550 / ~2.000 | 26 | No verificada | Textos por redactar y clasificar | `A/creative/composition.py:116` |
| ScrapeCreators | ✅ En producción | ~4.300 / ~3.100 | 26 | No verificada | Perfiles públicos consultados | `A/vendors/scrapecreators.py:109` |
| Zyte | Librería y prueba, sin uso en la app | ~1.700 / ~1.600 | 15 | No verificada | Direcciones públicas | `packages/scraper/src/qualify_scraper/client.py` |
| Pixabay y Pexels | ✅ Construido; producción sin confirmar | ~2.000 / ~1.100 | 4 | No verificada | Palabras buscadas | `A/stock` |
| Resend (correo) | ✅ En producción | ~3.200 / ~4.000 | 43 | No verificada | Correo y contenido del aviso | `A/mail/__init__.py:144` |
| Meegle | ✅ En producción | ~5.200 / ~3.900 | 35 | No verificada | Altas de clientes y tickets | `A/meegle` |
| Lark (avisos del equipo) | ✅ Construido; encendido sin confirmar | ~870 / ~420 | 7 | No verificada | Mensajes internos | `A/larkbot` |
| Langfuse | ✅ Aprobado (ADR 40) | ~750 / ~750 | 2 | No verificada | Registros de llamadas a la IA | `packages/shared/src/qualify_shared/observability.py` |
| Cloudflare R2 | ✅ En producción | ~2.300 / ~2.500 | 57 | No verificada | Fotos, videos y archivos | `packages/shared/src/qualify_shared/objects` |
| Supabase Auth | ✅ En producción | ~3.400 / ~5.600 | 34 | No verificada | Usuarios | `A/auth/config.py:52` |
| Avisos de soporte | ✅ Construido | ~850 / ~190 | 7 | No verificada | Mensajes internos | `A/support/webhook.py:99` |
| Fotos de perfil (unavatar.io) | ✅ Sin clave | No medido | — | No verificada | Nombres de usuario públicos | `Qualify/avatar_proxy.py:196` |
| Enlaces de Google Maps | ✅ Sin clave | No medido | — | No verificada | El enlace pegado | `A/whatsapp/maps_link.py:47` |

HeyGen está retirado (`Qualify/voice_lab.py:6`). Unsplash no tiene código. SonarQube y Hugging Face son herramientas del equipo.

### 10.4 Conectores nuevos, por valor, esfuerzo y evidencia

**Ningún cliente ha pedido ninguno.** Esfuerzo además del motor: S días · M una o dos semanas · L más `[SUPUESTO]`.

| Orden | Fuente | Para quién | Valor | Esfuerzo | Evidencia de demanda | Veredicto |
|---|---|---|---|---|---|---|
| 1 | Sistema de pedidos propio de un negocio de comida | Comida | Fuente real, ya publicada | S | El sistema existe; nadie pidió sincronizarlo | Primer candidato tras la E2 |
| 2 | Sistema inmobiliario que administra el fundador | Inmobiliaria | Evita ofrecer lo vendido | M–L | Existe; la necesidad es hipótesis (`docs/arquitectura.md:408`) | Preguntar ya, construir tras el sí |
| 3 | [Alegra](https://developer.alegra.com/reference/post_webhooks-subscriptions): inventario y punto de venta | Comercio, CO y VE | Avisa altas, cambios y **borrados** | M | Ninguna | Cuando un cliente lo pida |
| 4 | [Wasi](https://api.wasi.co/docs/guide/properties.html), [Domus](http://apiv3get.domus.la/docs/3.0/inmuebles/lista), [Tokko](https://developers.tokkobroker.com/docs/status_choices-1): CRM inmobiliarios | Inmobiliaria | Código y estado | M cada uno | Presentes en el mercado (`docs/oferta-mercado-inmobiliario.md:120-122`); no sabemos si algún cliente los usa | Cuando un cliente lo pida. En Wasi vimos «vendida», no «reservada» |
| 5 | [Fudo](https://soporte.fu.do/es/articles/11939789-api-publica-de-proposito-general), [Loggro](https://developer.loggro.com/reference/introduccion-restobar), [Siigo](https://www.siigo.com/blog/siigo-api/), Loyverse `[NV]`: puntos de venta | Comida, CO (Fudo también UY) | Productos y precios | M cada uno | Ninguna. Fudo y Siigo solo dan acceso en ciertos planes | Cuando un cliente lo pida |
| 6 | Shopify y [WooCommerce](https://woocommerce.github.io/woocommerce-rest-api-docs/) | Tiendas en línea | Productos con código estable | M–L | Ninguna | Cuando un cliente lo pida |
| 7 | Mercado Libre Inmuebles `[NV]` | Inmobiliaria | Estado incompleto | M | Ninguna | Cuando un cliente lo pida |
| — | [PedidosYa](https://developer.pedidosya.com/en/documentation/introduction), [Rappi](https://dev-portal.rappi.com/dev-portal/en/api-reference/menu-rests-api/), [Bsale](https://docs.bsale.dev/), [Toteat](https://toteat.com/es-co/precios), Ciencuadras, InfoCasas | — | Bajo o inaccesible | L | Ninguna | Descartar por ahora. La API de catálogo de PedidosYa excluye restaurantes; Bsale no opera en CO, VE ni UY |
| — | Fincaraíz, Metrocuadrado, Rent-A-House, TuInmueble | — | Sin documentación pública encontrada `[NV]` | — | Ninguna | Descartar. No se extraen sin permiso |

Vendty, Treinta, Saint y Profit: no confirmamos que tengan API pública, lo que no prueba que no exista. **Reservas:** no se investigó ningún sistema de reservas; queda como hueco. Properati tampoco se investigó.

---

## 11. Revisión de la app de Meta: la nuestra y la de Corsair

| | Qualify | Corsair |
|---|---|---|
| Estado | App publicada. **Solicitud no enviada**, ningún acceso avanzado pedido (panel de Meta, 2026-12-25) | «both Meta apps are in Development mode with App Review pending» ([PR 3817](https://github.com/corsairdev/corsair/pull/3817), fusionado el 2026-12-15) |
| Permisos con acceso avanzado aprobado | **Ninguno** | **No encontramos evidencia de ninguno** |
| Qué significa | Un cliente externo aún no puede conectar por sí mismo todo lo que necesita permisos avanzados | Usar su app gestionada **no** evitaría la espera |

**Permisos nuestros**

| Grupo | Permisos |
|---|---|
| En la cola, sin enviar (16) | `Human Agent`, `pages_manage_ads`, `ads_read`, `ads_management`, `pages_manage_metadata`, `pages_messaging`, `instagram_manage_messages`, `instagram_manage_comments`, `instagram_content_publish`, `whatsapp_business_messaging`, `pages_show_list`, `business_management`, `pages_read_engagement`, `public_profile`, `whatsapp_business_management`, `instagram_basic` |
| Plan del primer envío (8) | `pages_show_list`, `business_management`, `pages_read_engagement`, `instagram_basic`, `instagram_content_publish`, `instagram_manage_comments`, `pages_manage_metadata`, `instagram_manage_messages` |
| **Falta en la cola** | `catalog_management` (m-25026261), que necesita el catálogo de WhatsApp. Tampoco está `leads_retrieval`, que piden los formularios de anuncios |

**Sin probar o sin zanjar**

- La cola tiene 16 permisos y el plan del primer envío, 8. Hay que decidir cuál se envía (m-24786384, m-24789556).
- La verificación de acceso (m-24789561) sigue en curso, pero Meta publicó que «Access Verification is no longer required». Nadie lo ha confirmado para nuestra app.
- **Esta épica no depende de esa revisión:** ninguna de las cuatro entregas pide permisos nuevos a Meta. Solo el botón «Actualizar también en WhatsApp» usa `catalog_management`, y hereda la espera que ya tiene el catálogo de WhatsApp.

---

## 12. Comparación de conectores

> **La comparación de §12.1 a §12.5 es en papel.** Solo Corsair se ejecutó, y contra servicios simulados (§12.6). Este documento **no elige ninguna**: el fundador decide con los resultados completos de SUG-00.

### 12.1 Los tres a fondo

| Criterio | Corsair | Activepieces | Windmill |
|---|---|---|---|
| Qué es | Biblioteca que guarda permisos de clientes y llama a servicios | Plataforma de automatización con conectores listos | Plataforma para programar tareas internas |
| Licencia para un SaaS comercial | Apache 2.0 ([repo](https://github.com/corsairdev/corsair)). Sin trabas vistas | Núcleo MIT; carpetas `ee` de pago ([licencia](https://github.com/activepieces/activepieces/blob/main/LICENSE)). Usarla oculta está permitido | AGPLv3 y partes propietarias; exige licencia comercial para vender una función construida encima ([licencia](https://github.com/windmill-labs/windmill/blob/main/LICENSE)). Usarla oculta es **ambiguo** |
| Qué queda fuera de lo gratis | La pantalla de conexión, las aprobaciones y las apps ya registradas, que ofrece su servicio alojado ([Hub](https://docs.corsair.dev/hub/manual-vs-hub)) | Incrustar, marca propia, roles, claves de API y conexiones globales; un solo proyecto de equipo ([código](https://github.com/activepieces/activepieces/blob/main/packages/core/shared/src/lib/ee/billing/index.ts)) | 3 espacios de trabajo, 50 usuarios, sin auditoría ([precios](https://www.windmill.dev/pricing)) |
| Marca blanca | La pantalla la haríamos nosotros. Su nube gratuita lleva su marca | Desde US$ 36.000 al año ([precios](https://www.activepieces.com/pricing)) | Sin precio público ([docs](https://www.windmill.dev/docs/misc/white_labelling)) |
| Varios clientes | Separa por identificador de cliente dentro de la biblioteca ([docs](https://docs.corsair.dev/concepts/multi-tenancy)); no usa las reglas por negocio de Postgres | Separación lógica, a cargo de nuestro backend | 3 espacios no dan uno por cliente; se separa por rutas `[NV]` |
| Lenguaje para crear conectores | TypeScript | TypeScript | Python, TypeScript, Go, Bash, SQL y otros |
| Cómo se llama desde nuestro backend | Hay que escribir un servicio en Node. El [cliente Python](https://docs.corsair.dev/clients/python) solo sirve con su nube | Por HTTP, sin claves de API en la versión gratuita | API HTTP completa ([definición](https://github.com/windmill-labs/windmill/blob/main/backend/windmill-api/openapi.yaml)) |
| Servicio e infraestructura | Node 22 y Postgres o SQLite. Memoria medida: 94 MB en reposo y hasta 401 MB en ráfagas (§12.6) | Postgres y Redis, mínimo 2 vCPU y 4 GB ([docs](https://github.com/activepieces/activepieces/blob/main/docs/install/options/docker-compose.mdx)): todo nuestro servidor | Postgres; 2 núcleos y 4 GB `[NV]` |
| Quién mantiene los conectores | Equipo y comunidad, en buena parte generados `[NV]` | La mayoría, la comunidad ([docs](https://github.com/activepieces/activepieces/blob/main/docs/build-pieces/building-pieces/overview.mdx)) | Comunidad, con aprobación `[NV]` |
| Crear uno nuevo | Referencia: Sheets ~3.300 líneas, Shopify ~5.000 | De 34 a 314 archivos en los revisados | Una función en Python o TypeScript |
| Seguridad | Permisos cifrados por cuenta; sin auditoría ni avisos publicados vistos ([página](https://corsair.dev/security)) | 9 avisos en 18 meses: 1 crítico, 3 altos ([lista](https://github.com/activepieces/activepieces/security/advisories)) | 5 avisos en 18 meses: 2 altos ([lista](https://github.com/windmill-labs/windmill/security/advisories)) |
| Madurez | Desde octubre de 2025; empresa de 2 personas ([YC](https://www.ycombinator.com/companies/corsair)); 416 versiones en [npm](https://registry.npmjs.org/corsair); 15.545 estrellas | 26.306 estrellas, ~355 contribuidores, versión 0.95.0 | 19.254 estrellas, ~185 contribuidores, versión 1.921.1 |

### 12.2 Cobertura real

No se compara el número total: cada herramienta cuenta cosas distintas. Se mira leer, paginar, enterarse de cambios y de borrados.

| Fuente | Corsair | Activepieces | Windmill |
|---|---|---|---|
| Google Sheets | Lee por rango, sin páginas. Avisa cambios con un paso extra en la hoja. **No detecta filas borradas** | Lee varias filas; páginas `[NV]`. Avisa filas nuevas o cambiadas. **No borradas** | 25 scripts; avisa filas nuevas. Páginas y borradas `[NV]` |
| Excel (Microsoft) | Lee tablas y rangos, con páginas. Sin avisos | Lee filas y tablas; páginas `[NV]`. Revisa cada tanto. **No borradas** | 13 scripts; avisa filas nuevas. Páginas y borradas `[NV]` |
| Google Drive | Archivos y avisos de archivo, no de filas; páginas `[NV]` | Lista archivos; páginas `[NV]`. Avisa archivos nuevos o cambiados | 29 scripts; avisos con canal de 24 h |
| Shopify | Productos con páginas; avisa altas, cambios y **borrados**. Tiendas de terceros: pegar una clave o usar su app | Lee todo, **con páginas**; avisa cambios, **no borrados**. Sin permiso público para tiendas ajenas | 73 scripts; sin avisos en su biblioteca |
| WooCommerce | Lee con páginas; avisa altas, cambios y borrados | Lee **con páginas**; avisa altas, cambios y borrados | 8 scripts; sin avisos |
| Airtable | Lee con páginas; aviso genérico, borrados `[NV]` | Lee; páginas `[NV]`. Revisa cada tanto | 21 scripts; sin avisos |
| Postgres | **No tiene** | Consulta y filas nuevas; páginas `[NV]` | 4 scripts y aviso propio |

Páginas y borrados de los scripts de Windmill: `[NV]`. **Lo que sale de aquí:** en hojas de cálculo, que es lo que pidió el fundador, la comparación para detectar bajas la hacemos nosotros con Corsair y con Activepieces. Con Windmill no está verificado, y el plan no cuenta con que la haga.

### 12.3 En papel: Nango, Composio, Paragon, Merge y Python propio

| | Nango | Composio | Paragon | Merge | Python propio |
|---|---|---|---|---|---|
| Alojarlo nosotros | Gratis solo permisos y paso de llamadas; sin sincronización, avisos ni marca propia ([docs](https://nango.dev/docs/guides/platform/self-hosting)) | Solo plan empresa ([precios](https://composio.dev/pricing)) | Solo plan empresa ([precios](https://www.useparagon.com/pricing)) | De pago ([precios](https://www.merge.dev/pricing)) | Es nuestra app |
| Licencia | ELv2 ([licencia](https://github.com/NangoHQ/nango/blob/master/LICENSE)) | SDK MIT `[NV]` | Comercial | Comercial | Nuestra |
| Sheets · Excel · Drive | Sí · sí · sí `[NV]` | Sí · sí · sí `[NV]` | Sí · sí · no listado | Solo archivos `[NV]` | Se escribe lo que haga falta |
| Shopify · WooCommerce · Airtable · Postgres | Sí · sí · sí · no hallado `[NV]` | Con app propia · no hallado · sí · vía Supabase `[NV]` | Sí · sí · sí · no listado | No hallados `[NV]` | Igual |
| Borrados | Comparando lecturas completas `[NV]` | Sin documentar | Tras lectura completa diaria `[NV]` | Marca de borrado `[NV]` | Nuestra comparación |
| Lenguaje · llamada desde Python | TypeScript · HTTP | — · SDK Python | — · HTTP `[NV]` | — · SDK Python | Python · directa |
| Marca blanca | No en la versión gratuita | Logo y estilos, con dominio de Composio ([docs](https://docs.composio.dev/docs/white-labeling-authentication)) | Plan Pro, a pedido `[NV]` | No verificado | Total |
| Dónde quedan permisos y datos | Su nube, cifrados ([docs](https://nango.dev/docs/guides/platform/security)) | Su nube | Su nube, o propia de pago `[NV]` | Su nube | Nuestra base |
| Resultado | **No pasa a la prueba:** gratis solo aporta el permiso; de pago es el único razonable de los cuatro | **Descartado:** pensado para agentes de IA, borrados sin documentar, precios contradictorios | **Descartado:** precio oculto y nuestra nube solo en plan empresa | **Descartado:** precio, y no lee filas ni Shopify | **Rival en serio** (§12.5) |

### 12.4 Costo mensual con 10, 100 y 1.000 clientes

US$ al mes, sin servidor ni horas de trabajo. Una conexión por cliente. «Diaria» y «cada hora» son 30 y 720 lecturas por cliente al mes `[SUPUESTO]`.

| Opción | 10 | 100 | 1.000 | Nota |
|---|---|---|---|---|
| Corsair, alojado por nosotros | 0 | 0 | 0 | Más un servicio Node |
| Corsair, su nube | 0 | 200 | 200 | Gratis hasta 50 conexiones; Pro US$ 200 ([precios](https://corsair.dev/developers)). Tope del plan Pro `[NV]` |
| Activepieces Community | 0 | 0 | 0 | Más otro servidor de 4 GB |
| Activepieces incrustado | 3.000 | 3.000 | 3.000 | US$ 36.000 al año, «desde» |
| Activepieces Team, diaria | 200 | 200 | 200 | Cupos de créditos |
| Activepieces Team, cada hora | 200 | 354 | 4.890 | US$ 0,007 por crédito extra |
| Windmill Enterprise | 170 | 170 | 170 | Ejemplo de su página `[NV]` para nuestro uso |
| Nango, solo permisos | 0 | 50 | 290 | US$ 0,29 por conexión, mínimo US$ 50 ([precios](https://nango.dev/pricing)) |
| Nango, con lectura cada hora | No calculado | ~101 | ~1.010 | Lectura de 5 s `[SUPUESTO]` |
| Composio, cada hora | Dentro del cupo | Dentro del cupo | ~620 | `[NV]`: sus páginas se contradicen |
| Paragon | No publicado | No publicado | No publicado | — |
| Merge | 650 | 6.500 | 65.000 | Precio de lista |
| Python propio | 0 | 0 | 0 | Construir 1.600–2.450 líneas estimadas `[SUPUESTO]`, con motor, y otro tanto de pruebas |

En ninguna opción se incluye la revisión anual de seguridad de Google (US$ 500–4.500), que solo aplica si se pide acceso amplio a Drive ([Google](https://developers.google.com/health/app-verification)).

### 12.5 Python propio contra una herramienta

Hoy se justifican **dos** conectores con cuenta del cliente: hoja privada de Google y Excel de Microsoft. Con tan pocos:

| | Python propio | Corsair | Activepieces Community |
|---|---|---|---|
| Qué ahorra | Nada | El permiso y su renovación | Muchos conectores |
| Qué sigue siendo nuestro | Todo | Pantalla, regreso del permiso, comparación, sugerencias | Lo mismo |
| Qué agrega | Nada | Un servicio Node | Otro servidor y Redis |
| Permiso de Google | Por archivo elegido, el más simple | Su conector pide por defecto acceso a todo Drive, que Google clasifica como restringido ([Google](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)). Se pudo bajar a «por archivo» con un ajuste no documentado (§12.6) | Nuestra app; alcance por comprobar |
| Salida | — | Media: exportar permisos, comprobado (§12.6) | Alta: conexiones y flujos quedan dentro |

**Lectura en papel, no decisión:** con dos o tres fuentes, hacerlo en Python parte con ventaja, porque lo difícil (comparar y no equivocarse) lo hacemos igual. Corsair ganaría si los clientes piden varios proveedores con permiso. Activepieces es el rival más completo en conectores, pero no cabe en el servidor actual. Windmill queda detrás por licencia ambigua y menor cobertura, no por costo.

**Solo lo decide la prueba con cuentas reales:** si el permiso por archivo de Google deja leer la hoja y dura en el tiempo, y qué responde Google cuando el cliente quita el acceso.

### 12.6 Prueba de Corsair (2026-12-25)

> **Qué vale esta prueba.** Se ejecutó el código real de Corsair, sin Hub ni nube, con dos negocios inventados y con **Google y Microsoft simulados** en la propia máquina. No hubo cuentas, claves ni datos reales. Muestra cómo se comporta Corsair; no muestra cómo responden Google y Microsoft. Las versiones y el detalle están en las notas técnicas de m-25414885.

| Pregunta | Hojas de Google | Excel, leyendo celdas | Excel, bajando el archivo (conector de OneDrive) |
|---|---|---|---|
| ¿Separa dos negocios? (50 lecturas intercaladas) | ✅ 50 de 50 | ✅ 50 de 50 | ✅ 50 de 50, archivo idéntico |
| ¿Se detectan un precio cambiado y una fila borrada? | ✅ comparando lecturas completas. Su copia guardada deja filas viejas: no se usa | ✅ comparando lecturas completas | ✅ comparando archivos completos |
| ¿Error claro si quitan el permiso? | ✅ «revoked», distinto de una falla temporal | ✅ igual | ✅ igual |
| ¿Alguna falla parece éxito? | ⚠️ Sí: `getRows` acepta una página HTML | ✅ Ninguna de las probadas | ⚠️ Sí: acepta una página HTML, un archivo vacío o uno cortado |
| Permiso que pide por defecto | Todo Drive | Leer y escribir archivos | Leer y escribir todos los archivos |
| ¿Se puede bajar a solo lectura? | A «por archivo», con un ajuste no documentado | A `Files.Read`, con el mismo ajuste | A `Files.Read`, con el mismo ajuste |

- **Memoria.** 94 MB en reposo; de 217 a 293 MB tras 200 lecturas, según la función y el tamaño de la hoja; de 368 a 401 MB en ráfagas de 2.000 a 6.000 lecturas de hojas de Google. **Supera el umbral de 250 MB en ráfagas.** Con OneDrive, 188 MB al bajar un archivo de 15 MB.
- **Permisos y salida.** Los permisos se guardan cifrados. Exportarlos se comprobó con hojas de Google. Los tres conectores aceptan nuestra propia app.
- **Excel con cuentas personales.** Microsoft dice que la lectura de celdas no admite cuentas personales ([Microsoft](https://learn.microsoft.com/en-us/graph/api/worksheet-usedrange)). En cambio, bajar el archivo sí, con permiso de solo lectura ([Microsoft](https://learn.microsoft.com/en-us/graph/api/driveitem-get-content)).
- **Lo que cambia para la fase 2.** Con Excel conviene **bajar el archivo completo y leerlo con el lector de la E1** (SUG-04), en vez de leer celdas. Así hay un solo lector y sirve para cuentas personales. Vale con Corsair o con Python propio.
- **Lo que tendríamos que poner nosotros.** Comprobar que lo recibido es un Excel completo antes de comparar, escribir las tablas de Corsair y registrar un destino para los archivos de más de 700.000 bytes: por encima de ese tamaño no devuelve el contenido.

**Sin responder, necesita cuentas reales:** si el permiso por archivo de Google deja leer la hoja; si `Files.Read` basta en una cuenta personal de Microsoft; cómo limitar Microsoft a un solo archivo (con `Files.Read` se pueden leer todos los del dueño); cuánto duran los permisos; los errores reales, y la verificación de cada app. Tampoco se probaron un rival, un servidor Postgres ni tres proveedores confirmados por clientes.

### 12.7 Hallazgos previos del pedido: qué se confirmó

| Hallazgo | Resultado |
|---|---|
| Corsair: TypeScript, Apache 2.0, varios clientes | ✅ Confirmado. La separación es solo lógica |
| Corsair: plugins de Sheets, Excel y Shopify | ✅ Confirmado, con límites: Excel sin avisos; Shopify de terceros pide pegar una clave o usar su app |
| Corsair sin Hub: hacemos pantalla y regreso del permiso | ✅ Confirmado, **y también** la pantalla de aprobaciones |
| Corsair desde Python exige un servicio aparte | ⚠️ Matizado: cierto si lo alojamos; su nube tiene cliente Python |
| Activepieces: 777 integraciones, TypeScript, MIT, incrustar desde US$ 36.000 | ✅ Confirmado ([lista](https://www.activepieces.com/pieces)) |
| Windmill: lenguajes, más de 200 tipos de recurso que no son conectores | ✅ Confirmado, y son más (327 en su [biblioteca](https://hub.windmill.dev)) |
| Windmill: AGPLv3 y licencia comercial | ✅ Confirmado. Además, su imagen gratuita incluye código que no es abierto |
| PR 3817 de Corsair pendiente de Meta | ⚠️ Corregido: ya se fusionó, pero la revisión **seguía pendiente** |
| No migrar Instagram, Meta Ads ni WhatsApp | ✅ Se sostiene |
| Google Business Profile solo si cubre reseñas | ❌ El plugin de Corsair no las lista |

---

## 13. Las cuatro respuestas pedidas

### 13.1 ¿Qué construimos nosotros y qué reutilizamos?

| Pieza | Primera versión | Fase 2 | Qué se reutiliza de `A/connections` |
|---|---|---|---|
| Pantalla para conectar | Sí | Se amplía | Nada; patrón de «Tus redes» |
| Regreso del permiso (*callback*: la dirección a la que vuelve el cliente tras aceptar) | No hace falta | Sí, con cualquier herramienta sin servicio alojado | `state_token.py`, adaptado: hoy solo sirve al flujo de cuentas conectadas |
| Renovar permisos | No hace falta | Sí, salvo que lo haga la herramienta | `locks.py`, para que no renueven dos a la vez |
| Guardar el permiso cifrado | Solo el enlace de la lista | Sí | `crypto.py` |
| Avisos automáticos (*webhooks*) | No: se revisa cada cierto tiempo | Opcional: avisan que el archivo cambió, no qué fila | — |
| Comparar, sugerir, historial, deshacer | **Siempre nosotros** | Igual | — |

`social_connections` **no** sirve: exige una página vinculada. Los permisos van en tabla propia, como en Canva y Pinterest.

### 13.2 ¿Qué exige Google para leer hojas de clientes?

| Camino | Qué exige | Encaje |
|---|---|---|
| **Hoja compartida por enlace, con clave nuestra** | La guía general de Google lo permite para archivos públicos ([Google](https://developers.google.com/workspace/guides/create-credentials)). La página de Sheets no lo repite: **sin probar** | Primera versión, tras SUG-00 |
| Permiso solo sobre el archivo que el cliente elige (`drive.file`) | No sensible: verificación básica y de marca ([Google](https://developers.google.com/workspace/drive/api/guides/api-specific-auth)). Que el permiso dure sin el cliente presente: `[NV]` | Preferido para la fase 2 |
| Leer todas sus hojas (`spreadsheets.readonly`) | Sensible: marca, justificación y video, hasta 10 días ([Google](https://developers.google.com/identity/protocols/oauth2/production-readiness/sensitive-scope-verification)) | Solo si el anterior falla |
| Leer todo su Drive (`drive.readonly`) | Restringido: lo anterior y una revisión de seguridad anual de US$ 500–4.500 ([Google](https://developers.google.com/health/app-verification)) | Descartado |
| Compartir la hoja con una cuenta nuestra | Permitido, pero exige comprobar de quién es cada hoja | No se recomienda |

Mientras la app de Google esté en modo de prueba admite 100 usuarios y el permiso vence a los 7 días ([Google](https://support.google.com/cloud/answer/15549945)). La verificación de marca pide dominio, página de inicio y política de privacidad, y tarda de 2 a 3 días hábiles.

### 13.3 ¿Sirve Activepieces Community como motor interno oculto?

**Técnicamente sí, con reservas; hoy no conviene.** La licencia lo permite y acepta permisos obtenidos con nuestra propia app y pantalla. En contra: la versión gratuita no trae claves de API; las credenciales de los clientes compartirían un proyecto y la separación dependería solo de nuestro código; pide Redis y un servidor de 4 GB; y no detecta filas borradas. No se ejecutó: no sabemos cómo se comporta con varios clientes.

### 13.4 ¿Cuánto cuesta reemplazar la herramienta y cómo la aislamos?

**Regla:** la herramienta entrega filas; Qualify decide qué significan. Todo conector, propio o ajeno, cumple el mismo contrato de tres acciones:

| Acción | Qué devuelve |
|---|---|
| Revisar (`check`) | Pestañas, columnas y una muestra |
| Leer (`read`) | Filas, resultado y si la lectura fue **completa**. Si no puede afirmarlo, dice que no, y entonces no hay retiros |
| Desconectar (`disconnect`) | Borra el permiso y la dirección |

| Qué cambiaría | Costo |
|---|---|
| Comparación, sugerencias, historial, frenos | Cero |
| Fuentes de la primera versión | Cero: no hay permisos de clientes |
| Permisos con **nuestra** app de Google o Microsoft | Se mueven, si la herramienta deja exportarlos. **Es condición para aceptar cualquiera** |
| Permisos con la app de la herramienta | Todos los clientes vuelven a conectar |

---

## 14. Historias

**Las 17 tienen ticket en Meegle, en Backlog y ligado a la épica** (columna «Ticket»). Prioridad según `docs/formato-tickets-meegle.md`: P1 bloquea otro trabajo · P2 normal · P3 cuando haya hueco. Tamaño con pruebas `[SUPUESTO]`: S < 300 líneas · M 300–900 · L > 900.

| Orden | Historia | Ticket | Entrega | P | Tamaño | Depende de | Área dueña |
|---|---|---|---|---|---|---|---|
| 1 | SUG-00 · Pruebas previas: clave de Google y conectores | m-25414885 | E1 | P1 | S (tope: 2 días + medio día; se comprueba el día 8) | Proyecto de Google y dos cuentas de prueba | arquitectura |
| 2 | SUG-01 · Guardar un precio solo sobre el que se vio | m-25414886 | E1 | P1 | S | — | backend, UI |
| 3 | SUG-02 · Historial de cambios y deshacer | m-25414887 | E1 | P1 | M | 01 | backend |
| 4 | SUG-03 · Fuentes, lecturas, comparación, sugerencias y frenos | m-25414888 | E1 | P1 | L | 02 | backend |
| 5 | SUG-04 · Leer Excel y CSV | m-25414890 | E1 | P1 | M | 03 | backend, plataforma |
| 6 | SUG-05 · Pantalla «Tus datos al día» | m-25414894 | E1 | P1 | L | 03, 04 | UX, UI |
| 7 | SUG-06 · Archivo en una dirección web, con frecuencia | m-25414895 | E2 | P2 | M | 04 | backend |
| 8 | SUG-07 · Hoja de Google por enlace | m-25414897 | E2 | P2 | M | 00, 06 | backend, plataforma, UI |
| 9 | SUG-08 · Aviso de lo que quedó viejo y correo de fallas | m-25414898 | E2 | P2 | M | 02, 05, 06 | backend, UI |
| 10 | SUG-12 · Inmueble con estado | m-25414889 | E4 | P2 | M | 02 | backend |
| 11 | SUG-13 · Ficha y filtro de inmuebles | m-25414893 | E4 | P2 | M | 12 | UI, backend |
| 12 | SUG-14 · Inmuebles desde Excel | m-25414900 | E4 | P2 | S | 04, 05, 12 | backend |
| 13 | SUG-09 · Lector de página listo para repetirse | m-25414891 | E3 | P2 | M | 03 | backend |
| 14 | SUG-10 · Página web revisada cada cierto tiempo | m-25414899 | E3 | P2 | M | 06, 09 | backend |
| 15 | SUG-11 · Medir el lector | m-25414896 | E3 | P2 | M | 09 | datos |
| 16 | SUG-16 · Sugerencias de datos del negocio | m-25414902 | E3 | P2 | M | 03, 05, 09, 10 | backend, UI |
| 17 | SUG-15 · Hoja privada de Google y cuenta de Microsoft | m-25414901 | Fase 2 | P3 | L | 00, 06 y un cliente que lo pida | backend |

SUG-00 va primera porque el pedido exige que una prueba sin ejecutar sea la primera historia. **No frena la E1:** SUG-01 puede empezar el mismo día. Quienes la esperan son SUG-07 y SUG-15.

**Criterios comunes a todas:**

- **Separación entre negocios.** Dado dos negocios con fuentes, cuando uno consulta sugerencias, historial o fuentes, entonces solo ve lo suyo; hay una prueba automática con dos negocios.
- **Repetición segura.** Dado el mismo trabajo ejecutado dos veces, cuando termina, entonces el resultado es el mismo que una sola vez.
- **Textos** en español según §6, y 360 px en lo que ve el dueño.

### SUG-00 · Pruebas previas: clave de Google y conectores

**E1 · P1 · S (tope: 2 días + medio día; se comprueba el día 8) · Arquitectura · Depende de:** un proyecto de Google Cloud y dos cuentas de prueba.
**Avance (2026-12-25):** Corsair probado con servicios simulados (§12.6). Ningún criterio está cumplido todavía: falta la parte con cuentas reales, la clave de Google y el rival.
**Historia:** Como fundador, quiero ver resultados reales antes de elegir una herramienta, para no construir sobre un supuesto.
- **Clave de Google (medio día).** Dada una hoja nuestra compartida por enlace, cuando se lee con una clave, entonces queda anotado si funciona y qué responde con la hoja compartida, privada y borrada. Si falla, se evalúa «Publicar en la web» antes de SUG-07.
- **Prueba 1.** Dados dos clientes de prueba que conectan cada uno su hoja, cuando cada uno lee, entonces ninguno ve datos del otro.
- **Prueba 2.** Dado que en una hoja se cambia un producto y se borra otro, cuando se vuelve a leer, entonces se detectan el cambio y la baja.
- **Prueba 3.** Dado que el cliente quita el acceso, cuando toca la siguiente lectura, entonces hay un error claro y **ninguna sugerencia se cierra**.
- **Quién se prueba.** Dadas las tres pruebas, cuando se ejecutan, entonces se hacen con Corsair sin Hub y con el mejor rival (en papel, Python propio; Activepieces si el fundador lo prefiere), y se anotan resultados, no opiniones.
- **Tope.** Dado que pasan 2 días en conectores, cuando no hay resultado, entonces se para y se informa lo que falta.
- **Comprobación del día 8, fuera del tope.** Dado el permiso que cada cuenta de prueba dio el día 1, cuando llega el día 8, entonces se lee otra vez sin que nadie vuelva a conectar y se anota si el permiso sigue vivo. Son minutos, no otro día de prueba. La app de Google debe estar en estado **«En producción»** desde el día 1: en «Prueba» el permiso vence a los 7 días (§13.2) y el resultado no diría nada. Si publicarla exige antes la verificación de marca `[NV]`, se anota y esta comprobación espera; hasta entonces ese umbral queda **sin responder**.

**Umbrales que inclinan la decisión** `[SUPUESTO]`:

| Opción | Qué tendría que pasar |
|---|---|
| Python propio | El permiso por archivo funciona con dos cuentas, sigue vivo en la comprobación del día 8 y el conector queda bajo 600 líneas |
| Corsair | Acepta nuestra app con permiso por archivo, deja exportar permisos, separa dos negocios, usa menos de 250 MB y hay 3 o más proveedores con permiso confirmados por clientes |
| Activepieces | 5 o más fuentes pedidas por clientes que pagan y presupuesto para otro servidor |

**Fuera:** código de producto. **Evidencia:** pedido del fundador, «SPIKE DE CONECTORES». La E1 no espera a esta historia; SUG-07 y SUG-15, sí.

### SUG-01 · Guardar un precio solo sobre el que se vio

**E1 · P1 · S · Backend y UI · Depende de:** nada.
**Historia:** Como dueño, quiero que corregir una descripción no cambie mi precio, para no volver a uno viejo sin darme cuenta.
- Dado que abrí un producto con precio $ 6.000 y otro proceso lo cambió a $ 6.500, cuando guardo solo la descripción, entonces el precio queda en $ 6.500.
- Dado el mismo caso, cuando también cambio el precio, entonces no se guarda y veo: «El precio cambió mientras editabas: ahora es $ 6.500. ¿Cuál dejamos?».
- Dado que cambio el precio desde «Datos clave» de una pieza, cuando otro proceso lo cambió antes, entonces aplica la misma regla.
- Dado que nadie más lo cambió, cuando guardo, entonces funciona como hoy.

**Fuera:** historial. **Evidencia:** `Qualify/catalog_state.py:1319`, `Qualify/catalog_provider.py:124`, `:151`. Se copia el control que ya tienen las existencias (`A/catalog/service.py:451`).

### SUG-02 · Historial de cambios y deshacer

**E1 · P1 · M · Backend · Depende de:** SUG-01. Tabla nueva `catalog_changes`, en `catalog`.
**Historia:** Como dueño, quiero ver qué cambió y devolverlo, para dejar que los precios se actualicen sin miedo.
- Dado un cambio de precio, nombre o visibilidad, cuando se guarda, entonces queda antes, después, origen (a mano, automático, sugerencia, deshacer), quién y cuándo.
- Dado un cambio automático, cuando lo deshago, entonces vuelve el valor anterior y el historial muestra los dos movimientos.
- Dada una lectura que cambió 6 precios, cuando la deshago completa y yo ya había editado uno, entonces vuelven 5 y se dice cuál no.
- Dado un precio deshecho, cuando la fuente trae el mismo valor, entonces no se aplica otra vez.
- Dado un registro del historial, cuando alguien intenta modificarlo o borrarlo desde la app, entonces la base de datos lo impide.

**Fuera:** deshacer pedidos o mensajes enviados. **Evidencia:** decisión 3, «Solo los precios», con aviso y deshacer.

### SUG-03 · Fuentes, lecturas, comparación, sugerencias y frenos

**E1 · P1 · L · Backend · Depende de:** SUG-02. Tablas `catalog_sources`, `catalog_sync_runs`, `catalog_source_records`, `catalog_suggestions`, con reglas por negocio.
**Historia:** Como dueño, quiero que Qualify compare mi lista con lo que tiene, para ver solo lo que cambió.
- Dada una lista con productos nuevos, cambiados y ausentes, cuando se lee completa, entonces se cumplen las tablas de §5.2 y §5.4.
- Dado un producto ausente, cuando se cuentan sus ausencias, entonces se cumple §5.3. Hay una prueba automática por cada caso:
  - falta en menos lecturas seguidas de las que pide su tipo de fuente (archivo 1, enlace 2, página web 3): no se propone retirarlo;
  - dos lecturas completas con menos de 20 horas entre ellas: suman una sola ausencia;
  - reaparece en una lectura: la cuenta vuelve a cero;
  - otra fuente activa lo sigue trayendo: no se propone retirarlo;
  - lectura «sin cambios» tras una completa: suma; tras una parcial: no suma;
  - el dueño no declaró que la lista está completa: nunca se propone.
- Dada una lectura parcial, fallida o con cero filas, cuando termina, entonces hay **0** sugerencias de retiro nuevas y las abiertas siguen igual.
- Dado que faltan 18 de 40 productos vinculados, cuando termina la lectura, entonces no se aplica nada, tampoco precios, y la fuente pide confirmación.
- Dado un precio con cualquiera de los frenos de §5.4, cuando se compara, entonces es sugerencia y no se aplica solo. Hay una prueba por freno.
- Dada una sugerencia descartada, cuando la fuente repite el valor, entonces no reaparece; cuando trae otro, entonces sí.
- Dada una sugerencia abierta que deja de aplicar, cuando se lee de nuevo, entonces se cierra sola con su motivo (§4).
- Dadas dos aprobaciones a la vez, cuando se guardan, entonces se aplica una y la otra recibe «Ya estaba aplicado».
- Dado un precio automático, cuando se guarda, entonces lleva fuente, lectura, evidencia y versión del lector.
- Dada una sugerencia sin producto (horario, dirección), cuando se crea, entonces la tabla la admite y también hay una sola abierta por dato. La usa SUG-16.

**Fuera:** pantalla, tallas, cambios de descripción. **Evidencia:** pedido, puntos 2, 3, 4 y 5.

### SUG-04 · Leer Excel y CSV

**E1 · P1 · M · Backend y plataforma · Depende de:** SUG-03.
**Historia:** Como dueño, quiero subir la lista que ya tengo, para no escribir mis productos otra vez.
- Dado un `.xlsx` o `.csv` válido, cuando se sube, entonces se leen solo la pestaña y las columnas elegidas; el resto del libro no se guarda.
- Dada una celda numérica 12000, cuando se lee, entonces es 12.000; dado el texto «12.000», también; dado «12,000», entonces se pregunta.
- Dada una fórmula sin valor guardado, cuando se lee, entonces se informa «no pudimos leer el precio», nunca cero ni vacío.
- Dado un archivo de más de 5 MB, más de 50 MB ya descomprimido, 5.000 filas o 50 columnas `[SUPUESTO]`, con contraseña o `.xls`, cuando se sube, entonces se rechaza con el texto de §6.1. El tope descomprimido se revisa antes de abrir el libro.
- Dado un video en proceso, cuando llega una lista, entonces la lista no espera a que termine, y la memoria del `media-worker` queda bajo su límite de 768 MB, medida antes de activar.

**Fuera:** `.ods`, fórmulas. **Evidencia:** decisión 2. Requiere `openpyxl` y `defusedxml`, que hoy no están en `uv.lock`: son bibliotecas de Python, no un servicio nuevo.

### SUG-05 · Pantalla «Tus datos al día»

**E1 · P1 · L · UX y UI · Depende de:** SUG-03, SUG-04. Primero el diseño de `ux-designer`.
**Historia:** Como dueño, quiero revisar los cambios desde el celular entre clientes, para terminar en pocos minutos.
- Dado que no tengo lista, cuando entro, entonces veo el texto vacío de §6 y puedo conectar una en cinco pasos sin perder datos al volver atrás.
- Dadas 11 sugerencias, cuando selecciono las altas y las agrego, entonces se aplican juntas y veo cuántas quedaron y cuáles no.
- Dado un retiro, cuando lo reviso, entonces veo en cuántas publicaciones programadas y anuncios de carrusel está, y no puedo mezclarlo con otros tipos en un grupo.
- Dada una lista incompleta, cuando la abro, entonces veo la pregunta del freno general y ningún botón de aplicar todo.
- Dada una lista que vuelvo a subir y que cambió 6 precios sin mi aprobación, cuando termina la lectura, entonces veo **un solo** aviso: «Actualizamos 6 precios desde tu lista.» con **Ver cambios** y **Deshacer**. Sin este aviso no se enciende ningún precio automático.
- Dado ese aviso, cuando toco **Ver cambios**, entonces llego al historial de esa lectura; cuando toco **Deshacer**, veo «Vas a devolver 6 precios a como estaban antes de hoy.» y **[ Devolver 6 precios ]**.
- Dado un cambio en el historial, cuando toco **Deshacer**, entonces ocurre lo de SUG-02 y veo «Listo. Jugo de mango volvió a $ 6.000.»; si deshago la lectura completa, «Listo. Devolvimos 6 precios.»; si yo ya había editado uno, «Devolvimos 5 precios. El de Jugo de mango lo cambiaste tú después; lo dejamos como está.»
- Dado un ancho de 360 px, cuando uso cualquier paso, entonces no hay desplazamiento lateral y los botones miden 44 px o más.

**Fuera:** frecuencia y enlaces (E2); aviso de piezas, anuncios y catálogo de WhatsApp con el dato anterior (SUG-08). **Evidencia:** pedido, punto 6, y decisión 3, con aviso y deshacer.

### SUG-06 · Archivo en una dirección web, con frecuencia

**E2 · P2 · M · Backend · Depende de:** SUG-04.
**Historia:** Como dueño, quiero elegir cada cuánto se revisa mi lista, para no acordarme de subirla.
- Dada una fuente «una vez al día», cuando llega la madrugada del negocio, entonces se lee una vez; en «solo cuando yo lo pida», nunca sola.
- Dado que el archivo no cambió, cuando toca revisar, entonces no se vuelve a comparar y se anota «sin cambios».
- Dado un producto que se quitó de la lista una sola vez y un archivo que después queda igual, cuando pasa la segunda lectura con 20 horas o más desde la primera ausencia, entonces aparece la sugerencia de retiro, aunque esa lectura sea «sin cambios».
- Dado que la última lectura con ese contenido fue parcial, cuando se repite sin cambios, entonces no suma ninguna ausencia.
- Dada una falla temporal, cuando ocurre, entonces reintenta a 1, 5, 15 y 60 minutos y avisa a la quinta.
- Dado un enlace que devuelve una página en vez de un archivo, cuando se lee, entonces no se toca el catálogo y se ve el mensaje de §6.1.
- Dada una suscripción inactiva o una fuente en pausa, cuando toca revisar, entonces no se lee.
- Dado cualquier enlace, cuando se registra una falla, entonces el enlace completo no aparece en los registros.

**Fuera:** Dropbox y Excel guardado en Drive. **Evidencia:** decisiones 2 y 5.

### SUG-07 · Hoja de Google por enlace

**E2 · P2 · M · Backend, plataforma y UI · Depende de:** SUG-00, SUG-06. Requiere una clave nueva de Google en producción.
**Historia:** Como dueño, quiero pegar el enlace de mi hoja, para seguir usándola como siempre.
- Dado un enlace compartido, cuando lo pego, entonces veo mis pestañas y elijo una; renombrarla después no rompe nada.
- Dada una hoja privada, cuando la pego, entonces veo: «No pudimos abrir tu lista. En Google toca Compartir, elige “Cualquier persona con el enlace” como Lector y pega el enlace de nuevo.»
- Dado que dejo de compartirla, cuando falla dos veces seguidas, entonces veo en la app el aviso de §6.5 y **no cambia ningún producto ni sugerencia**.
- Dado un enlace de OneDrive o SharePoint, cuando lo pego, entonces veo el texto de §6.1 con el botón para subir el archivo.
- Dado el aviso de §6.1, cuando pego el enlace, entonces ya lo vi antes.

**Fuera:** hojas privadas. **Evidencia:** decisión 5, «Google y directo».

### SUG-08 · Aviso de lo que quedó viejo y correo de fallas

**E2 · P2 · M · Backend y UI · Depende de:** SUG-02, SUG-05, SUG-06. Amplía el aviso de precios que ya entregó SUG-05.
**Historia:** Como dueño, quiero saber qué quedó con el dato anterior, para corregirlo antes de que salga.
- Dada una pieza programada con un producto cuyo precio cambió o que se archivó, cuando ocurre, entonces el aviso la cuenta y lleva a ella; la pieza no se cancela sola.
- Dado un anuncio de carrusel activo con ese producto, cuando ocurre, entonces se nombra; para otros anuncios el aviso es general y no promete exactitud.
- Dado un producto cargado en el catálogo de WhatsApp, cuando cambia, entonces aparece **Actualizar también en WhatsApp**, y sin ese toque no se envía nada a Meta.
- Dadas dos fallas seguidas de una fuente, cuando ocurre la segunda, entonces sale **un** correo con el texto de §6.5, y no otro hasta que la fuente se recupere y vuelva a fallar.

**Fuera:** pausar anuncios, rehacer piezas solo. El aviso de precios es de SUG-05. **Evidencia:** pedido, punto 7.

### SUG-09 · Lector de página listo para repetirse

**E3 · P2 · M · Backend · Depende de:** SUG-03.
**Historia:** Como dueño con página web, quiero que Qualify la lea con cuidado, para que no me proponga errores.
- Dado el lector actual, cuando se mueve a un lugar común, entonces la carga del menú de WhatsApp funciona igual que hoy.
- Dada una página cortada, con 50 productos o con alguno descartado, cuando se lee, entonces el resultado es «parcial».
- Dada una página con datos estructurados, cuando se lee, entonces se usan antes que la IA.
- Dados dos productos con el mismo nombre y distinto precio, cuando se leen, entonces se marcan como dudosos en vez de perder uno.
- Dada una cita que sigue igual en la página, cuando la IA responde otra cosa, entonces no hay cambio.

**Fuera:** seguir enlaces, páginas que solo se arman en el navegador. **Evidencia:** decisión 1, «De ese lector».

### SUG-10 · Página web revisada cada cierto tiempo

**E3 · P2 · M · Backend · Depende de:** SUG-06, SUG-09.
**Historia:** Como dueño, quiero que mi página y Qualify digan lo mismo, para no corregir en dos lugares.
- Dado que el texto de la página no cambió, cuando toca revisar, entonces no se llama a la IA, el costo es cero y, si la última lectura con ese texto fue completa, se suma una ausencia a lo que faltaba; a la tercera se propone el retiro.
- Dado el tope de US$ 1 por negocio al mes `[SUPUESTO]`, cuando se alcanza, entonces se deja de leer con IA hasta el mes siguiente y el dueño ve en la ficha de su página: «Llegamos al límite de lecturas de tu página por este mes. La revisaremos otra vez el día 1. Tus productos siguen igual. Si cambió algo, corrígelo en Galería o sube tu lista en Excel.»
- Dado un precio leído por IA, cuando la decisión D1 es «sí», entonces es sugerencia de un toque; cuando es «no», entonces se aplica solo con todos los frenos, cita sin cambios y salto máximo de 15 % `[SUPUESTO]`. **Es un solo ajuste**, no dos construcciones.
- Dado un precio de los datos estructurados, cuando pasa los frenos, entonces se aplica solo en los dos casos.
- Dado un producto ausente, cuando no se cumplen las cinco condiciones de §5.3, entonces no se propone retirarlo.
- Dados 25 días sin que nadie abra la app, cinco antes de la pausa `[SUPUESTO]`, cuando se cumplen, entonces sale un correo. Asunto: «Vamos a pausar la revisión de tu página». Texto: «Hace 25 días que no entras a Qualify. Si no entras en los próximos 5 días, dejaremos de revisar tu página. Tus productos se quedan como están.» **[ Abrir Qualify ]**
- Dados 30 días sin que nadie abra la app `[SUPUESTO]`, cuando toca revisar, entonces no se lee y, al volver, el dueño ve: «Pausamos la revisión de tu página porque llevabas 30 días sin entrar.» **[ Volver a revisarla ]**

**Fuera:** estado de inmuebles desde la web. **Evidencia:** decisiones 1, 2 y 3.

### SUG-11 · Medir el lector

**E3 · P2 · M · Datos · Depende de:** SUG-09.
**Historia:** Como fundador, quiero saber cuántas veces se equivoca, para decidir si sus precios se aplican solos.
- Dados 300 cambios de precio o más, de 15 páginas o más, cuando se comparan con la verdad revisada por una persona, entonces se informa cuántos precios equivocados pasan los frenos.
- Dado **cero** equivocados, cuando el fundador lo aprueba, entonces se cambia el ajuste de SUG-10. Con uno o más, sigue como sugerencia.
- Dada la medición, cuando termina, entonces quedan costo y calidad reales en `docs/modelos-generativos/pruebas.md`.

**Fuera:** cambiar de modelo. **Evidencia:** no hay calidad medida, solo una estimación con un modelo anterior y un uso real (`docs/modelos-generativos/pruebas.md:3583-3650`).

### SUG-12 · Inmueble con estado

**E4 · P2 · M · Backend · Depende de:** SUG-02, por el historial y deshacer. Agrega `kind` a `brand_products` y la tabla `brand_property_details`.
**Historia:** Como asesor, quiero que un inmueble tenga su estado, para dejar de ofrecer lo que ya se vendió.
- Dado un inmueble, cuando se guarda, entonces tiene operación, estado (disponible, reservado, vendido, arrendado, retirado), tipo, zona, área, habitaciones, baños y código.
- Dado que pasa a vendido, arrendado o retirado, cuando se guarda, entonces deja de ofrecerse en Crear y en las respuestas, en la misma operación.
- Dado cualquier inmueble, cuando se arma el carrito, el pago o el catálogo de WhatsApp, entonces **no aparece**. Hay una prueba por cada lugar.
- Dados los productos existentes, cuando se actualiza la base, entonces todos quedan como «producto» y nada cambia.
- Dado un estado marcado por error, cuando se deshace, entonces vuelve el anterior y los dos movimientos quedan en el historial de SUG-02, que aquí se amplía al estado.

**Fuera:** portales, menú propio de inmuebles. **Evidencia:** decisión 4, «Primera version». La necesidad en el mercado es hipótesis (`docs/demanda-ventas-inmobiliario.md:580-591`).

### SUG-13 · Ficha y filtro de inmuebles

**E4 · P2 · M · UI y backend · Depende de:** SUG-12.
**Historia:** Como asesor, quiero ver y cambiar el estado en un toque, para hacerlo al salir de una visita.
- Dado un inmueble en Galería, cuando lo abro, entonces veo su estado en texto y lo cambio en un toque.
- Dado el filtro por estado, cuando elijo «Vendidos», entonces los veo: no desaparecen de Galería.
- Dada una pregunta de un cliente, cuando el asistente redacta, entonces conoce operación, zona y estado, y no ofrece uno no disponible. Una persona aprueba, como siempre.
- Dado un anuncio de un inmueble, cuando se crea, entonces la categoría de vivienda sigue la decisión D5 del ADR 38: apagada, salvo donde Meta la exige.

**Fuera:** piezas de «¡Vendido!» hasta responder D3. **Evidencia:** decisión 4.

### SUG-14 · Inmuebles desde Excel

**E4 · P2 · S · Backend · Depende de:** SUG-04, SUG-05 (donde se aprueba en grupo), SUG-12.
**Historia:** Como asesor, quiero que mi lista actualice precios y me avise lo vendido, para no revisarlos uno por uno.
- Dada una lista nueva con 25 inmuebles, cuando se lee, entonces hay 25 sugerencias de alta y **ninguna ficha creada**; cuando las apruebo en grupo, entonces cada inmueble queda con su código, operación, estado, zona, área y precio.
- Dado un precio de $ 1.250.000.000, cuando se lee y apruebo el alta, entonces se guarda completo.
- Dado un inmueble que en la lista dice «vendido», cuando se lee, entonces se crea una sugerencia y **el estado no cambia solo**.
- Dado que ya lo marqué a mano, cuando la lista lo confirma, entonces la sugerencia se cierra sola.
- Dada una palabra de estado que no conocemos, cuando se conecta la lista, entonces se pregunta a qué estado equivale.

**Fuera:** estado desde la web. **Evidencia:** pedido, punto 8. El diseño la marcaba como recortable; aquí **no lo es**, porque sin ella ningún estado llega de una fuente. Con las equivalencias puede crecer a M.

### SUG-15 · Hoja privada de Google y cuenta de Microsoft

**Fase 2 · P3 · L · Backend · Depende de:** SUG-00, SUG-06 y un cliente que lo pida.
**Historia:** Como dueño, quiero conectar mi cuenta, para no tener que compartir mi lista por enlace.
- Dada la herramienta elegida por el fundador tras SUG-00, cuando se construye, entonces cumple el contrato de §13.4.
- Dado que elijo un archivo, cuando doy permiso, entonces Qualify solo accede a ese archivo. Con Microsoft está sin resolver cómo limitar el permiso a un archivo (§12.6).
- Dado un Excel en una cuenta de Microsoft, cuando toca revisar, entonces Qualify baja el archivo completo, comprueba que no está vacío ni cortado y lo lee con el lector de la E1.
- Dado que quito el permiso, cuando toca revisar, entonces veo el aviso y no se cierra ninguna sugerencia.
- Dado que desconecto, cuando confirmo, entonces el permiso guardado se borra.

**Evidencia:** decisión 5 la deja para la fase 2. Demanda: hipótesis.

### SUG-16 · Sugerencias de datos del negocio

**E3 `[SUPUESTO]` · P2 · M · Backend y UI · Depende de:** SUG-03, SUG-05, SUG-09, SUG-10.
**Historia:** Como dueño, quiero que me avisen si mi horario, dirección o formas de pago no coinciden con mi página, para no dar un dato viejo.
- Dado que mi página dice un horario distinto, cuando se lee, entonces aparece una sugerencia con la frase de la página. **Nunca se aplica sola.**
- Dado que la apruebo, cuando se guarda, entonces cambian los datos del negocio y veo: «Listo. Tu menú de WhatsApp tiene su propio texto; revísalo también.» **[ Abrir mi menú ]**
- Dado que la descarto, cuando la página repite el dato, entonces no reaparece.
- Dado que la página ya no menciona el horario, cuando se lee, entonces no se propone borrar nada.
- Dado un cambio aprobado, cuando lo deshago, entonces vuelve el dato anterior, salvo que lo haya editado después.

**Fuera:** domicilio, reservas, página web y textos del menú. **Evidencia:** pedido, «Todas las sugerencias… deberían aparecer», y §1.1. El historial de SUG-02 solo cubre productos: hay que extenderlo aquí.

---

## 15. Riesgos, supuestos, choques y decisiones abiertas

### 15.1 Riesgos

| # | Riesgo | Qué lo reduce |
|---|---|---|
| R1 | Se construye algo que nadie usa: no hay demanda pedida | La E1 ya sirve sola, y las métricas de §2.4 muestran si se usa antes de seguir |
| R2 | Una lectura mala vacía el catálogo | Solo una lectura completa propone retiros, nunca automáticos, y el freno general (§5.5) |
| R3 | Un precio equivocado llega al menú y a las respuestas en el acto | Frenos, muestra confirmada, aviso, deshacer y medición del lector |
| R4 | La clave de Google no funciona con hojas compartidas | Se prueba antes de la E2. Alternativa: «Publicar en la web», más difícil para el dueño |
| R5 | El servidor de 4 GB se queda sin memoria | Topes de archivo, medición previa junto a un video, y otro proceso como alternativa |
| R6 | Un cambio de precio corta un pedido en curso | Revisión de madrugada por defecto y aviso en «Cada hora» |
| R7 | Una respuesta ya redactada sale con el precio viejo | Hoy pasa igual. Queda anotado; conviene una historia aparte |
| R8 | El dueño comparte por enlace costos o datos de clientes | Aviso antes de pegar; Qualify guarda solo las columnas elegidas |
| R9 | Demasiadas sugerencias cansan al dueño | Revisión en grupo, un aviso por lectura, y solo nombre, precio y existencia en la lista |
| R10 | Una página cambia y mete texto para engañar a la IA | Lo leído es dato, nunca instrucción; los frenos aplican igual |
| R11 | Un inmueble aparece en un carrito o en un pago | Una prueba automática por cada lugar (SUG-12) |

### 15.2 Supuestos numéricos

Todos `[SUPUESTO]`: valores de arranque, no mediciones. Donde el estudio daba dos, se tomó el del diseño aprobado.

| Tema | Valor de arranque | Otro valor en el estudio |
|---|---|---|
| Salto de precio que pide aprobación | 30 % (15 % si algún día la IA aplica sola) | 50 % |
| Freno general | Falta más del 30 %, con un mínimo de 5 | — |
| Cambio masivo de precios | Más del 50 %, con un mínimo de 10 | — |
| Ausencias seguidas para un retiro | Archivo 1 · enlace 2 · web 3 | — |
| Filas ilegibles admitidas | 5 % | — |
| Tamaño del archivo | 5 MB, 50 MB descomprimido, 5.000 filas, 50 columnas | 10 y 100 MB |
| Frecuencia por defecto | Enlace diaria · web semanal | — |
| Límites por negocio | 3 fuentes, 5 revisiones a mano al día, US$ 1 de IA al mes | — |
| Costo de leer una página | US$ 0,02–0,045; peor caso US$ 0,297. Con revisión diaria y cuatro cambios al mes, US$ 0,08–0,18 por negocio | Estimado con un modelo anterior, sin medir |
| Conservar lecturas sin cambios | 90 días | — |
| Pausa por inactividad (web) | 30 días, con un correo 5 días antes | — |
| Metas de §2.4, umbrales de SUG-00, tamaños y esfuerzos | Los de cada tabla | — |
| Lugar de SUG-16 | Entrega 3 | El diseño no la incluía |

### 15.3 Choques con decisiones firmadas

**Nada se reabre sin la firma del fundador.** El pedido manda leer los ADR 23, 29, 38, 46 y 48 y no reabrir una decisión firmada; no dice que los cinco lo estén. En `docs/arquitectura.md` solo el 38 figura aprobado entero. El 23, el 29 y el 48 dicen `PROPUESTO`; dos de ellos tienen partes firmadas: del 29, D1 (2026-11-13, `docs/arquitectura.md:302`), y del 48, D1 y D2. El 46 dice `PROPUESTO` en la tabla y `FIRMADO 2026-11-05` en su archivo. **Conviene corregir esos estados.** Aquí se respetan todos.

| Decisión | Qué se propone | Evidencia nueva | Cómo se concilia |
|---|---|---|---|
| Asistido, nunca autónomo (ADR 21c) | Precios que cambian solos | La decisión 3 del fundador | Un precio no es un envío, pero cambia lo que responde el menú. Frenos, aviso y deshacer. **Conviene firmarlo aparte** |
| ADR 48, D2: una persona carga el catálogo de WhatsApp | Nada distinto | Los precios automáticos harán más frecuente el caso que D2 anotó como motivo para reabrirse (`docs/opciones-catalogo-whatsapp.md:22`) | Botón en el aviso; lo toca una persona |
| Sin importar hojas de cálculo ni código de producto (`docs/opciones-catalogo-whatsapp.md:30`) | Leer Excel | Decisión 2 | Era un supuesto nuestro, no una firma. `brand_products` sigue sin código |
| Origen de cada dato (`docs/arquitectura.md:15`) | Precios automáticos y aprobación en grupo | — | La excepción solo cubre lo aprobado uno por uno. Se guarda el origen completo |
| ADR 38, D5: vivienda apagada por defecto | Nada distinto | — | El diseño técnico pedía exigirla en todo inmueble; **se sigue la firma** |
| ADR 23, 29 (con D1 firmada) y 46 | Nada distinto | Los conectores no evitan la revisión de Meta (§11) | No se migra nada |
| ADR 31: un solo Postgres | Nada distinto | — | El trabajo pendiente vive en Postgres |

**Borrador para el ADR 53** (número libre hoy; lo redacta `principal-architect`): motor propio de fuentes y sugerencias en Postgres, dentro del `media-worker`; precios de datos exactos automáticos con frenos y deshacer; lo demás con aprobación; conectores detrás de un contrato propio. **Lo reabriría:** 5 fuentes con permiso pedidas por clientes que pagan, que el lector supere su medición, menos de 500 MB libres en el servidor, o más de 1 % de precios automáticos deshechos en un mes `[SUPUESTO]`.

### 15.4 Decisiones abiertas para el fundador

| # | Pregunta | Recomendación | Si dice que no |
|---|---|---|---|
| **D1** | ¿Los precios que la **IA** lee de una página empiezan como sugerencia de un toque, hasta medir el lector? **Esto acota su respuesta 3**; es una propuesta que espera su sí | **Sí.** El lector comprueba que el número esté en la página, no que sea el precio vigente: puede ser el tachado o el de otra talla. Archivo, enlace y datos estructurados sí se aplican solos | Se aplican solos con frenos más estrictos (SUG-10). Es un ajuste, no rehacer |
| **D2** | ¿«Primera versión» pueden ser cuatro entregas, con inmuebles en paralelo a partir de SUG-02? | **Sí.** Junto es demasiado para un lanzamiento | Decir qué entrega va primero |
| **D3** | ¿Un inmueble reservado se sigue mostrando? ¿Se harán piezas de «¡Vendido!»? | **Ocultar el reservado**, visible en Galería con su estado. «¡Vendido!», después | SUG-12 cambia una regla; SUG-13 suma poder elegir vendidos |
| **D4** | ¿Firma el ADR 53, y con él que un precio automático es compatible con «asistido, nunca autónomo»? | **Sí, antes de encender cualquier precio automático** | Todo precio pasa a sugerencia |
| **D5** | ¿El menú de WhatsApp debe leer horario, dirección y pagos de los datos del negocio? | **Sí, en una historia aparte.** Mientras haya dos lugares, uno estará viejo | SUG-16 sigue avisando que hay que revisar el menú |

---

## 16. Para empezar la entrega 1

```text
/qualify-team-dev Entrega 1 de la épica m-25414879 «Sugerencias y sincronización de datos»:
«Subo mi Excel y reviso los cambios».

Lee primero: docs/epica-sugerencias-sincronizacion.md (§4, §5, §6, §14 y §15).
Los tickets ya existen, ligados a la épica: usa los de la lista y no crees otros.
Antes de escribir código confirma que el fundador respondió D2 y D4 (§15.4). D1 no frena esta entrega.

Orden y área dueña (la 1 y la 2 empiezan a la vez; la 1 no frena a las demás):
1. SUG-00 · m-25414885 · Pruebas previas                             → principal-architect (máximo 2 días y medio, y una comprobación el día 8)
2. SUG-01 · m-25414886 · Guardar un precio solo sobre el que se vio  → backend-engineer + reflex-ui-engineer (S)
3. SUG-02 · m-25414887 · Historial de cambios y deshacer             → backend-engineer (M, migración)
4. SUG-03 · m-25414888 · Fuentes, comparación, sugerencias y frenos  → backend-engineer (L, migración); principal-architect revisa las tablas
5. SUG-04 · m-25414890 · Leer Excel y CSV, bucle en media-worker     → backend-engineer + platform-engineer (M)
6. SUG-05 · m-25414894 · Pantalla «Tus datos al día», con el aviso
   de precios y Deshacer                                           → ux-designer (diseño, puede empezar ya), luego reflex-ui-engineer (L)
Inmuebles (SUG-12 y SUG-13) no son de esta entrega: si el fundador dijo sí a D2, pueden ir en
paralelo solo cuando SUG-02 esté en main.

Reglas que no se negocian:
- Una lectura fallida o incompleta nunca propone retiros. Un retiro nunca es automático.
- Sin SUG-01, SUG-02 y el aviso con Deshacer de SUG-05 en main no se enciende ningún precio automático.
- tenant_id y RLS en cada tabla nueva, con prueba de dos negocios.
- Nada se envía a Meta desde la sincronización.
- El bucle nuevo corre dentro de media-worker, sin servicio nuevo y sin ciclos entre módulos.
- Comprueba el número de migración contra main al empezar (0216 el 2026-12-25).
- El repositorio es público: datos de prueba inventados.
Un PR por historia. No elijas herramienta de conectores: eso sale de SUG-00.
```

---

## 17. Lo que no se sabe y otras fuentes

**Vacíos y contradicciones del estudio, sin suavizar**

- **Clave de Google:** la guía general y la página de Sheets no coinciden en detalle. Sin prueba, no se da por hecha.
- **El lector no está medido:** ni calidad ni costo. En su único uso real encontró 22 productos, y nadie comparó sus precios con el menú.
- **Orden de las fuentes:** el estudio de demanda y la decisión 2 no coinciden (§9.2).
- **Estado de un inmueble:** la web no lo da. Para un negocio que solo tenga página, «ya se vendió» lo marca una persona.
- **Tiempo de un retiro desde la web:** unas tres semanas con revisión semanal.
- **Conectores de redes:** no se compararon operación por operación (§10.2). Composio publica precios contradictorios, Paragon ninguno, y no sabemos cómo cuenta Activepieces sus créditos si lo alojamos nosotros.
- **Páginas de proveedores** leídas con un extractor automático: conviene revisar la cita literal antes de usarla fuera de aquí.

**Otras fuentes oficiales usadas en el diseño**

- Límites de Sheets, 300 lecturas por minuto por proyecto: https://developers.google.com/workspace/sheets/api/limits
- Valores sin formato: https://developers.google.com/workspace/sheets/api/reference/rest/v4/ValueRenderOption
- Pestañas ocultas visibles para quien tiene la hoja: https://support.google.com/docs/answer/1218656
- «Publicar en la web»: https://support.google.com/docs/answer/183965
- Enlaces de OneDrive y SharePoint, siempre con cuenta: https://learn.microsoft.com/en-us/graph/api/shares-get
- Saber si un archivo cambió (`ETag`): https://www.rfc-editor.org/rfc/rfc9110.html#name-if-none-match
- `openpyxl` y su aviso de seguridad: https://openpyxl.readthedocs.io/en/stable/
- Puntos y comas en es_CO: https://raw.githubusercontent.com/unicode-org/cldr/main/common/main/es_CO.xml

**Documentos relacionados:** `docs/adr-48-catalogo-whatsapp-carga-por-api.md`, `docs/adr-38-anuncios-meta.md`, `docs/adr-46-google-ads-lectura-mcc.md`, `docs/opciones-catalogo-whatsapp.md`, `docs/ux-guia-navegacion.md`, `docs/perfil-cliente-pyme.md`.
