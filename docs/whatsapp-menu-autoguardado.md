# Autoguardado del editor de menús de WhatsApp

**Estado: [EN CONSTRUCCIÓN 2027-01-02].** Las dos decisiones de la sección 7 las tomó el dueño del ticket. La
fila del registro de decisiones (`docs/arquitectura.md` §6, ADR 56) sigue `[PROPUESTO]`, sin firma del fundador.

| Parte | Estado |
|---|---|
| 1. Base: tabla, servicio y pruebas | Construida. La usa la parte 2 |
| 2. Autoguardado en el editor | Construida y apagada (`QUALIFY_MENU_AUTOSAVE`); probada en el navegador a 360 px y en computador |
| 3. Limpieza de pantalla | Construida y apagada con el mismo interruptor; probada en el navegador a 360 px y en computador |

La sección 1 describe el editor antes de las partes 2 y 3, que es también el de hoy con el interruptor apagado; la
4, cómo queda al encenderlo. Lo que solo se dedujo leyendo el
código está marcado «por lectura».

Archivos del editor: `Qualify/whatsapp_menu_state.py` (estado), `whatsapp_menu_vm.py` (formulario),
`whatsapp_tab_menu.py` (pantalla), `whatsapp_menu_map_state.py` (mapa) y `whatsapp_menu_undo.py` («Deshacer»).
Servicio: `packages/api/src/qualify_api/whatsapp/menus/repository.py`.

## La idea

Lo que el dueño escribe se guarda solo en **un borrador por menú**, aunque esté a medias o tenga errores. El
borrador no es una versión y el código que responde a los clientes no puede leerlo. Al volver, desde
cualquier aparato, el menú se abre donde quedó. **Publicar** sigue siendo la única forma de cambiar lo que
reciben los clientes, y es el momento en que nace una versión.

## 1. Cómo funciona hoy

| Pieza | Qué hace | Dónde |
|---|---|---|
| Edición | Toda edición pasa por `_apply`: valida, toma una copia para «Deshacer» y marca `dirty` | estado |
| Guardar | Solo sin errores. Crea la versión siguiente con el menú bloqueado | estado; `save_version` |
| Versiones | No se reescriben ni se borran: la app solo puede cambiar `published_at` y `published_by_user_id`. No hay límite de retención | migración `0058` |
| Publicar | Guarda si hay cambios y mueve `published_version_id` | estado; `publish_version` |
| Lo que recibe el cliente | Se lee solo la versión a la que apunta `published_version_id` | `load_published_menu_for_phone` |
| Conflicto | `expected_latest` contra la última versión. Si hay una más nueva, no escribe y ofrece «Quedarme con lo mío» o «Usar lo que se guardó» | `save_version`; estado |
| Abrir | Abre la versión más nueva, publicada o no | estado |
| Cambiar de menú o versión | Con cambios pregunta: «Guárdalos o se pierden» | estado; formulario |
| Lugar de cada paso en el mapa | Se guarda al instante, aparte de las versiones | migración `0218`; mapa |
| Origen de un cambio con IA | Modelo y versión de la instrucción, en la versión guardada | migración `0219` |

El formulario de pedido ya guarda contenido incompleto con una `revision` que sube y un conflicto que devuelve
lo guardado (`whatsapp_flow_drafts`, migración `0210`; `packages/api/src/qualify_api/whatsapp/order_form.py`).
Este diseño lo sigue.

**Qué se pierde hoy.** La sesión de cada pestaña se conserva en el servidor 7 días sin uso
(`Qualify/state_keepalive.py`), así que recargar la misma pestaña suele conservar los cambios. Se pierden al
cerrar la pestaña, cambiar de aparato, cerrar sesión, vencer la sesión o elegir «Cambiar sin guardar».

**Pérdida adicional (por lectura, sin reproducir).** La flecha «atrás» hacia la dirección de otro menú llama
a `open_menu` sin mirar `dirty` (`restore_flow`), y `open_menu` reemplaza el editor.

## 2. Opciones

| Criterio | **A. Tabla propia, un borrador por menú** | B. Reescribir la última versión sin publicar | C. Guardar en el navegador |
|---|---|---|---|
| Pasos a medias | Sí: guarda el formulario tal cual | No: una versión exige un menú válido | Sí |
| Ruido en la lista de versiones | Ninguno | Poco | Ninguno |
| Otra pestaña, aparato o persona | Revisión y aviso | `expected_latest` no detecta una reescritura | No pasa a otro aparato ni detecta a otra persona |
| Separación entre negocios | RLS, como las demás tablas | RLS existente | Ninguna; queda en celulares compartidos |
| Origen de la IA | Viaja con el borrador y pasa a la versión | Se mezcla con lo ya guardado | Lo declara el navegador: no es confiable |
| Efecto en clientes | Imposible: su rol no tiene permiso sobre la tabla | Posible: un chat puede apuntar a esa versión (`whatsapp_thread_state.menu_version_id`) | Ninguno |
| Volver atrás | Quitar la tabla no toca versiones | Habría que deshacer permisos y contenido reescrito | Fácil |
| Escrituras | Una fila por menú, reescrita | Igual, sobre el historial | Ninguna en la base |

**Elegida: A.** B rompe la regla de que una versión no cambia. C no cumple «desde cualquier lugar».

**Qué reabriría la decisión:** que dos personas editen el mismo menú a la vez con frecuencia (pediría mezclar
cambios paso por paso) o que los borradores se acerquen al límite de tamaño.

### Volumen

Medido con menús sintéticos y la misma serialización de «Deshacer» (`Qualify/whatsapp_menu_undo.py`):

| Menú | Tamaño |
|---|---|
| 12 pasos, 4 opciones, textos de 200 letras | 14 KB |
| 60 pasos, 5 opciones, textos de 300 letras | 88 KB |
| 60 pasos, 10 opciones, textos al máximo de 1.024 | 176 KB |

**Supuesto, no dato:** 4 sesiones de edición al mes por cliente y unas 150 escrituras por sesión dan 600
escrituras y cerca de 8 MB reescritos al mes, sobre una sola fila por menú. No hay proveedor ni costo por
unidad.

## 3. Diseño

### Tabla `whatsapp_menu_drafts`

| Columna | Tipo | Para qué |
|---|---|---|
| `menu_id` | uuid, clave primaria | Un borrador por menú |
| `tenant_id` | uuid, obligatorio | RLS. Llave compuesta `(menu_id, tenant_id)` → `whatsapp_menus (id, tenant_id)`, en cascada |
| `form` | jsonb, **puede ser nulo** | El formulario. Nulo = no hay cambios pendientes |
| `form_version` | int > 0 | Con qué forma se escribió |
| `base_version` | int ≥ 0 | La versión más nueva que el editor había visto (0 = ninguna) |
| `from_version_id` | uuid, puede ser nulo | De qué versión partió. Llave compuesta con `menu_id` |
| `revision` | int > 0 | Sube en cada cambio, también al vaciar |
| `ai_model_id`, `ai_prompt_version` | texto, los dos o ninguno | Origen de la IA, como en `0219` |
| `updated_by_user_id` | uuid, puede ser nulo | Quién escribió por última vez |
| `created_at`, `updated_at` | fecha con zona | |

- **Vaciar en vez de borrar la fila.** Si se borrara, la revisión volvería a 1 y una pestaña vieja con
  «revisión 1» podría escribir encima sin que nadie lo note. Al vaciar, el contenido desaparece y la revisión
  sigue subiendo.
- **RLS:** `ENABLE`, `FORCE` y la política con `NULLIF` en la misma migración, como `0218`.
- **Permisos:** `qualify_app` tiene SELECT, INSERT y UPDATE por columna, sin DELETE. `qualify_admin` tiene
  SELECT. `qualify_webhook_worker`, **ninguno**: esa es la garantía de que un borrador no llega a un cliente.
- **Tamaño:** el servicio rechaza más de 512 KB, unas 3 veces el caso extremo medido. Un CHECK de 1 MB sobre
  `octet_length(form::text)` queda como respaldo. También se rechazan el carácter nulo y el anidado
  excesivo, como en `order_form.py`.
- **Migración `0221`**, con `lock_timeout`. El downgrade quita la tabla: se pierden los borradores, no las
  versiones.

### Por qué el formulario y no el menú

Un menú con errores no se puede construir como `MenuDefinition`. Además, el formulario conserva lo escrito en
campos de otro tipo de paso, para no perderlo al cambiar de tipo. Se guarda el JSON de `_plain`
(`whatsapp_menu_undo.py`), que ya deja fuera los errores calculados; estos se recalculan al abrir.

**Si cambia la forma del formulario** (parte 2; el servicio guarda el formulario sin interpretarlo):

- `unpack` no sirve tal cual: falla con un campo que ya no existe. Hace falta un lector tolerante, que ignore
  campos desconocidos y complete los que falten con su valor por defecto.
- Agregar un campo con valor por defecto no cambia `form_version`. Renombrar o cambiar un significado la sube
  y exige una función de conversión, con una muestra guardada de cada versión en las pruebas.
- Un borrador ilegible, o escrito por código más nuevo, **no se borra ni se pisa**: se abre la última versión
  y se avisa.

### Servicio en `qualify_api`

En `MenuRepository`, con su gemelo en memoria. Las mismas pruebas corren contra los dos:

| Función | Regla |
|---|---|
| `get_draft(menu_id)` | Devuelve el borrador y su revisión, o solo la revisión si está vacío (0 = nunca hubo) |
| `save_draft(menu_id, form, form_version, base_version, from_version_id, expected_revision, ai, user_id)` | Mantiene vivo el menú con `_hold_live_menu`. Si ya está guardado igual: no escribe y devuelve la revisión. Revisión distinta, o `base_version` menor que la última versión: `MenuDraftConflict` con lo guardado y el número de la última versión. `base_version` mayor que la última versión, o IA con un dato en blanco: `InvalidMenuDraft` |
| `clear_draft(menu_id, expected_revision)` | Deja `form` nulo y sube la revisión. Si ya estaba vacío, no escribe |
| `save_version(..., draft_revision=None)` | En la **misma transacción** crea la versión y vacía el borrador, solo si su revisión es la indicada. Si es otra: `MenuDraftConflict` y no escribe nada. `None` no toca el borrador |
| `archive_menu` | Vacía el borrador de forma explícita: el menú archivado conserva su fila y la cascada nunca corre |

Detalles que evitan carreras:

- `save_version` toma el menú con `FOR UPDATE` y `save_draft` con `FOR KEY SHARE`: se excluyen y siguen el
  mismo orden de bloqueo.
- El reintento de una versión idéntica se reconoce **antes** de revisar el borrador. Si no, una respuesta
  perdida parecería un conflicto. Si el borrador sigue en la revisión indicada, ese reintento también lo vacía.
- «Ya está guardado igual» compara el formulario y también su forma, versión base, versión de origen e IA. Por
  eso «Quedarme con lo mío» sí escribe: mismo formulario, versión base nueva.
  El formulario se compara como JSON: el orden de las claves no cuenta, y `1`, `1.0` y `true` son distintos.
- Ni el borrador ni sus errores de validación se escriben en los registros. Un error de Postgres cita la fila,
  así que llega como `MenuDraftNotSaved`, solo con su código.

**El borrador se vacía** al publicar, al guardar una versión, al descartar, al deshacer hasta la última
versión y al eliminar el menú. No vence por tiempo.

## 4. Comportamiento en el editor

### Cuándo guarda

- `_apply(edited=True)` es el único punto de enganche. Deja la edición pendiente y arranca **un solo**
  guardador por pestaña: un evento `background=True`, sin retener el estado mientras escribe en Postgres.
- Espera **1,5 s** sin cambios, con un máximo de **10 s** si se escribe sin parar. Si algo cambió durante la
  escritura, da otra vuelta.
- Guarda **de inmediato** al cerrar un paso, salir del mapa, cambiar de menú o versión, crear un menú, ir a
  Catálogo, Pagos o Marca, y antes de publicar.
- El vaciado antes de reemplazar el editor va **dentro de `open_menu`**, no solo en el selector. Así cubre
  también la flecha «atrás». El cambio de número necesita lo mismo.
- El guardador lleva una marca con vencimiento. Si un despliegue lo mata, la siguiente edición o visita
  arranca otro; un simple «guardando» en verdadero quedaría trabado.

### Las últimas letras

1. El campo envía lo escrito a los 300 ms, y también al perder el foco o desmontarse
   (`react-debounce-input`: `forceNotifyOnBlur: true` por defecto y `flush` en `componentWillUnmount`).
2. Ya en el servidor, el guardado termina **aunque la pestaña se cierre**: Reflex no cancela los eventos
   normales al desconectarse (`event_processor.py`).
3. Al ocultarse la página, un script pequeño fuerza el envío del campo activo. Cubre el celular, donde el
   aviso de salida del navegador no es confiable. Hay que probarlo en un teléfono real. Al cerrar o
   devolverse, el mismo script corre antes de que Reflex cuelgue su conexión: por eso su aviso se
   registra en el `<head>` (`LAST_LETTERS_HEAD`), el primero de todos.
4. «Salir» y «Cambiar de negocio» guardan primero y esperan 3 s como mucho. Si no se pudo, «Salir» sigue de todos
   modos; «Cambiar de negocio» se detiene una vez y lo dice: esa pantalla se abandona y nadie más avisaría.
5. El aviso del navegador queda solo mientras algo no esté guardado, no mientras haya cambios sin publicar.

**Límite honesto:** si el celular se queda sin señal o el navegador muere antes del envío, esas últimas
letras se pierden. Si el servidor se reinicia en la espera, se pueden perder hasta unos 10 s de escritura
continua. Por eso «Guardado» aparece solo después de confirmar la base.

### Qué ve el dueño

| Situación | Texto |
|---|---|
| Escribiendo | «Guardando…» |
| Guardado | «Guardado. Tus clientes todavía no ven estos cambios.» |
| Con errores | «Guardado. Completa lo marcado para poder publicar.» |
| Falla, tras 3 intentos automáticos | «No pudimos guardar tus últimos cambios. No cierres esta página.» y «Reintentar» |
| Al volver | «Aquí están tus cambios sin publicar.» |
| Hay que elegir entre dos menús | «Tus cambios no se están guardando. Elige con cuáles te quedas.» y «Elegir» |
| Un borrador que no se pudo abrir, con cambios nuevos | «Estos cambios no se guardan solos.» y «Guardar ahora». Con errores, sin poder tocarlo: «Sin guardar: completa lo marcado en rojo.» |
| La versión se creó y publicar falló | «No pudimos confirmar que tu menú quedó publicado. Tus cambios están guardados. Toca otra vez «Publicar en mi WhatsApp» en un momento.» |
| Sobre «Descartar cambios», ya guardado y distinto de lo publicado | «Tus cambios ya están guardados. Tus clientes los verán cuando publiques.» |
| No se pudo guardar al cambiar de negocio | «No pudimos guardar tus últimos cambios en «…», así que sigues aquí. Si vuelves a cambiar de negocio sin guardarlos, se pierden.» |
| Igual a lo publicado | Ningún aviso |

Va en un lugar fijo, sin mover la pantalla. Cuando falla o hay que elegir, queda a la vista bajo el encabezado
al bajar, salvo que tape el campo donde se escribe. El lector de pantalla anuncia las fallas y el «Guardado» que
logra «Reintentar», no cada «Guardado»; lo que hay que elegir lo anuncia solo su tarjeta.

### Qué cambia de lo actual

| Hoy | Después |
|---|---|
| «Guardar sin publicar» | Desaparece (decisión 1) |
| Lista de versiones | Queda. Nace una al publicar y cuando la IA arma otra versión. La que no se ha publicado dice «Versión N · sin publicar» |
| «Cambios sin guardar» | «Cambios sin publicar» |
| Diálogo al cambiar de menú | Se guarda y cambia. Solo pregunta si el guardado falló |
| «Guardar y cambiar mis productos», bloqueado con errores | «Cambiar mis productos», sin bloqueo |
| «Armar otra versión con mis palabras» exige guardar | Cambios válidos: se conservan como versión antes de reemplazarlos. Con errores: pregunta si los reemplaza |
| Mejora del formulario de pedido, apagada con cambios | Se permite si son válidos, sobre esos cambios |
| Cambio pedido a la IA: «todavía no está guardado» | «Todavía no está publicado». El origen queda en el borrador |
| «Deshacer» | Igual: 20 cambios, solo en la sesión. Deshacer también se guarda |

**Un borrador que no se pudo abrir** no se pisa. «Guardar ahora» crea una versión con lo que hay en pantalla y deja
ese borrador como está. En ese menú siguen las preguntas de antes («Guárdalos o se pierden»), porque ahí nada se
guarda solo, y no se ofrece «Descartar cambios».

**Publicar** son tres pasos: guardar el borrador; crear la versión y vaciarlo, en una transacción; publicar, en otra.
Si falla el segundo, el borrador queda intacto. Si falla el tercero, los cambios ya no están en el borrador sino en la
versión más nueva, sin publicar: es la que se abre desde cualquier aparato, y volver a tocar publica esa misma.
Hacer todo en una sola transacción pediría una función nueva en el servicio. Si lo que hay en pantalla es igual a la
versión a la que vuelve «Descartar cambios», se publica esa versión y no nace otra.

**Armar otra versión con mis palabras.** La propuesta se abre sin preguntar. Al tocar «Usar esta versión», los cambios
válidos quedan primero como una versión; si hay algo por completar, pregunta: «¿Reemplazar tus cambios?». Si otra pestaña guardó antes, sale la tarjeta para elegir y la propuesta, que
ya se pagó, vuelve a abrirse después de elegir. Se pierde al abrir otro menú u otra
versión, al publicar o si «Deshacer» quita la tarjeta sin elegir.

`dirty` conserva su significado, «distinto de la versión de la que partió», porque publicar y varios
asistentes dependen de él. Lo pendiente de guardar es un dato nuevo y separado.

### Descartar

**«Descartar cambios»**, con confirmación: «Tu menú volverá a como lo ven tus clientes hoy.» Se aplica como
una edición más, así que «Deshacer» la revierte en esa sesión. El aviso «Listo…» trae ese botón hasta el siguiente
cambio. La confirmación dice qué se quita: lo que no se ha publicado o, si nunca se publicó, lo hecho después de la
última versión. Una versión sin publicar sigue en la lista.

- Si la versión publicada no es la más nueva, el borrador queda con una copia de la publicada. Si no, al
  recargar se abriría la más nueva y el descarte parecería no haber servido.
- Si el menú nunca se publicó, vuelve a la última versión y el texto lo dice. Sin versiones, no se ofrece.
- Si está en pausa, u otro menú ocupó su lugar, los clientes no lo ven: el texto nombra la versión. En el segundo
  caso es la más nueva entre las que se publicaron alguna vez, no la última en publicarse.
- Antes de descartar se guarda lo escrito y se vuelve a leer el menú. Si otra pestaña guardó algo, o cambió la versión
  publicada, no se descarta nada: se muestra lo nuevo y se dice. Con algo sin guardar aquí, sale la tarjeta.
- No se puede tocar cuando no hay nada que descartar, ni al mirar una versión antigua sin cambiarla.

### Dos pestañas, aparatos o personas

- Gana quien guardó primero; el segundo nunca lo pisa sin saberlo.
- Si el segundo no tenía nada pendiente, ve lo nuevo con un aviso corto.
- Si tenía algo escrito, se reutiliza la tarjeta actual, con «Quedarme con lo mío» y «Usar lo que se guardó».
  Mientras no elija, no se guarda nada y se dice. La tarjeta espera a que deje el campo donde escribe o toque
  «Elegir»: si no, correría ese campo hacia abajo.
- Al volver a la pantalla se compara la revisión. Hoy volver al mismo número no relee el menú,
  así que una pestaña vieja mostraría contenido viejo.
- **Versión antigua con un borrador existente:** se puede mirar sin tocar el borrador. Al primer cambio
  pregunta: «Ya tienes cambios sin publicar en este menú», con «Volver a esos cambios» o «Reemplazarlos».

## 5. La marca «Sin publicar»

Ya está en el mapa (PR #1366; reglas en `docs/design-system-mapa-menu.md`). Compara lo que hay en pantalla con la
versión publicada, esté guardado o no. El autoguardado no debe quitarla: solo la quitan publicar, descartar o
volver a escribir lo mismo.

## 6. Entrega

### Riesgos

| Riesgo | Defensa |
|---|---|
| Un borrador llega a clientes | El rol que responde no tiene permiso sobre la tabla; una prueba lo verifica |
| Un guardado tardío revive un borrador ya publicado | Revisión que nunca se reinicia, más `base_version` |
| Se guarda en el menú equivocado al cambiar rápido | El guardador toma juntos menú, formulario y revisión, y compara `_editor_mark` antes de tocar la pantalla |
| «Guardado» aparece antes de tiempo | Solo tras confirmar, y si lo enviado sigue siendo lo que hay en pantalla |
| El dueño cree que «Guardado» es «publicado» | El texto dice que los clientes todavía no lo ven |
| El editor se pone lento | La copia ya se calcula en `_apply`; se mide un menú de 60 pasos antes y después |

### Pruebas

- **Unitarias:** ida y vuelta del formulario con errores; lector tolerante y conversión; espera, máximo y
  edición durante la escritura; guardador vencido; reintentos; conflicto con y sin texto pendiente; deshacer
  hasta la versión; descartar con publicada distinta de la más nueva; origen de IA conservado.
- **Base de datos (hechas en la parte 1):** RLS entre dos negocios; permisos por rol, con el rol de clientes rechazado; dos
  escrituras con la misma revisión; `save_draft` contra `save_version` simultáneos; reintento tras respuesta
  perdida; versión y vaciado en una transacción; menú archivado; tamaño; ida y vuelta de la migración.
- **Navegador, a 360 px y en computador:** escribir y cerrar de inmediato, y abrir en otra sesión; recargar
  con un paso a medias; cambiar de menú y usar «atrás» al instante; dos pestañas; falla y «Reintentar»;
  **comprobar que lo que recibe el cliente no cambia hasta publicar**; descartar y deshacer.

### Tres PR

1. **Base:** migración, servicio y pruebas de base de datos. No cambia nada visible.
2. **Autoguardado:** guardador, apertura, indicador, conflicto y vaciado al cambiar. Con interruptor apagado.
   Mantiene el botón de guardar.
3. **Limpieza de pantalla:** quita el botón y los «guarda primero», agrega «Descartar cambios» y ajusta
   textos. Todo detrás del mismo interruptor. Con un borrador que no se pudo abrir, la forma de guardar es
   «Guardar ahora», junto al aviso.

El 2 y el 3 llevan sección «Pantalla» y revisión de UX. Conviene encender solo con el 3 desplegado: con el 2
solo, convivirían el guardado automático y los avisos de «guarda primero».

### Encender y volver atrás

- `QUALIFY_MENU_AUTOSAVE` (`off` por defecto) y `QUALIFY_MENU_AUTOSAVE_TENANTS`, igual que el mapa
  (`docs/design-system-mapa-menu.md` §8). Primero un negocio de prueba, luego todos. Una clave nueva
  en producción necesita el sí del fundador (`qualify-prod-ops`).
- **Apagado deja de escribir solo, pero sigue leyendo:** un borrador existente se abre como cambios sin
  guardar, con el botón de siempre. Apagarlo no esconde trabajo.
- Si se revierte el código, las filas quedan. Al volver, un borrador anterior a una versión nueva cae en la
  tarjeta de conflicto y no pisa nada.
- Cuando quede encendido para todos, se retiran el interruptor y los caminos viejos.

## 7. Decisiones del dueño del ticket

1. **«Guardar sin publicar» se quita**, en la parte 3. Cada publicación deja su versión y lo demás se guarda
   solo. Se pierde poder guardar a mano un punto intermedio sin publicarlo.
2. **Un solo borrador por menú para todo el negocio.** Quien abra el menú continúa donde quedó; si dos personas
   editan a la vez, la segunda elige. Uno por persona obligaría a juntar dos menús antes de publicar.

Lo demás tiene una respuesta técnica en este documento. La regla firmada no se toca: **solo el
dueño publica**.
